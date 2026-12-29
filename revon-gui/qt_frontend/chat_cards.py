"""Host-owned conversation cards. The view has no WebChannel or executable callbacks."""
from __future__ import annotations
from collections import OrderedDict
import hashlib
import json
from pathlib import Path
import re
import tempfile
import threading
import uuid
from PySide6.QtCore import QObject, Property, Signal, Slot, Qt, QSaveFile, QIODevice, QUrl
from revon.secrets import redact
from . import card_protocol as protocol
from .card_agents import TurnStop
from .store import SessionStore


def _token():
    return uuid.uuid4().hex


def _scope(session,turn):
    return hashlib.sha256((session+'\0'+turn).encode('utf8')).hexdigest()


def _persistable(row):
    safe={k:v for k,v in row.items() if k not in ('patch','markdown','work','live')}
    safe['cardId']=safe.pop('token')
    if safe['phase']=='pending':
        safe['phase']='expired'
    return safe


class TurnCards(QObject):
    changed=Signal()
    teamChanged=Signal()
    errorChanged=Signal()
    _present=Signal(object)
    _dismiss=Signal(str)
    _lane=Signal(str,object)
    def __init__(self,manager,session,turn):
        super().__init__(manager)
        self.manager=manager
        self.session=session
        self.turn=turn
        self.path=manager.path/(_scope(session,turn)+'.json')
        self._rows=[]
        self._tickets={}
        self._drafts={}
        self._view_state={}
        self._lanes={}
        self._status={}
        self._error=''
        self._present.connect(self._show,Qt.QueuedConnection)
        self._dismiss.connect(self._expire,Qt.QueuedConnection)
        self._lane.connect(self._receive_lane,Qt.QueuedConnection)
        try:
            if self.path.is_file() and self.path.stat().st_size<8*1024*1024:
                data=SessionStore.read(self.path,{})
                for item in data.get('cards',[])[:40]:
                    if not isinstance(item,dict) or not re.fullmatch('[0-9a-f]{32}',str(item.get('cardId',''))):continue
                    try:
                        visible=protocol.visual(protocol.normalize(item))
                        visible.update(token=item['cardId'],phase='submitted' if item.get('phase')=='submitted' else
                                       'display' if item.get('phase')=='display' else 'expired',
                                       answer=str(item.get('answer',''))[:12000])
                        if visible['type']=='todo':
                            visible['checked']=[i for i in item.get('checked',[]) if type(i) is int and 0<=i<len(visible['items'])]
                        self._rows.append(visible)
                    except (ValueError,KeyError,TypeError,AttributeError,OverflowError,RecursionError):
                        self._error='部分历史卡片不可用，原始对话仍然保留。'
                for item in data.get('team',[])[:12]:
                    if not isinstance(item,dict) or not isinstance(item.get('uid'),str):continue
                    self._status[item['uid']]={**item,'phase':item['phase'] if item.get('phase') in ('done','failed','stopped') else 'disconnected'}
        except (OSError,ValueError,KeyError,TypeError,AttributeError,RecursionError):
            self._error='部分历史卡片不可用，原始对话仍然保留。'

    rows=Property('QVariantList',lambda s:s._rows,notify=changed)
    turnId=Property(str,lambda s:s.turn,constant=True)
    team=Property('QVariantList',lambda s:list(s._status.values()),notify=teamChanged)
    error=Property(str,lambda s:s._error,notify=errorChanged)

    def _save(self):
        if self.manager.owner.demo:return
        try:
            rows=[_persistable(r) for r in self._rows]
            SessionStore.atomic(self.path,dict(cards=rows,team=list(self._status.values())))
        except OSError:
            self._warn('卡片只在当前窗口保留，本机存储失败。')

    def _warn(self,msg):
        self._error=msg
        self.errorChanged.emit()

    def new_cancel(self):
        def announce(event,row):
            if not self.manager.closed.is_set():
                self._lane.emit(event,row)
        return TurnStop(announce)

    @Slot(str,object)
    def _receive_lane(self,event,row):
        if event=='start':
            self._lanes[row.key]=row
            self._status[row.key]=dict(uid=row.key,role=row.role,phase='queued',round=0,detail='')
        elif row['uid'] in self._lanes:
            self._status[row['uid']]=row
            if row['phase'] in ('done','failed','stopped'):self._save()
        self.teamChanged.emit()

    @Slot(str,str)
    def control(self,key,action):
        if self.manager.owner.sessionId!=self.session:return
        lane=self._lanes.get(key)
        if lane and action in ('pause','resume','stop'):lane.change(action)

    def request(self,args,cancel):
        """Worker entry point. Await only decisions that need the learner/user."""
        try:
            spec=protocol.visual(protocol.normalize(args))
        except (ValueError,TypeError,OverflowError,RecursionError,KeyError) as exc:
            return {'ok':False,'error':str(exc)[:230] if isinstance(exc,ValueError) else '无效的卡片参数。',
                    'meta':{'execution_state':'not_started','error_code':'invalid_arguments'}}
        if cancel.is_set() or self.manager.closed.is_set():
            return {'ok':False,'error':'会话已停止。','meta':{'execution_state':'not_started'}}
        wait=spec['type'] in protocol.INTERACTIVE
        ticket={'id':_token(),'cancel':cancel,'event':threading.Event(),'wait':wait,'result':None,'spec':spec}
        self._present.emit(ticket)
        while not ticket['event'].wait(.08):
            if cancel.is_set() or self.manager.closed.is_set():
                if not self.manager.closed.is_set():
                    self._dismiss.emit(ticket['id'])
                return {'ok':False,'error':'用户没有提交本次卡片。','meta':{'execution_state':'not_started','error_code':'cancelled'}}
        answer=ticket['result']
        return {'ok':answer is not None,'content':json.dumps(answer,ensure_ascii=False,allow_nan=False,separators=(',',':')),
                'error':'' if answer is not None else '本轮卡片数量过多或已停止。',
                'meta':{'execution_state':'completed' if answer is not None else 'not_started','source':'conversation_card'}}

    @Slot(object)
    def _show(self,t):
        if self.manager.closed.is_set() or t['cancel'].is_set():
            t['event'].set()
            return
        spec=t['spec']
        key=t['id']
        item={**spec,'token':key,'phase':'pending' if t['wait'] else 'display','answer':''}
        old=next((i for i,c in enumerate(self._rows) if spec['type'] in ('progress','model','agent') and
                  c['type']==spec['type'] and c['title']==spec['title']),None)
        if old is not None:
            self._rows[old]=item
        elif len(self._rows)<32 and sum(len(str(r)) for r in self._rows)+len(str(item))<=1500000:
            self._rows.append(item)
        else:
            t['event'].set()
            return
        if t['wait']:
            self._tickets[key]=t
            self.manager.update_waiting(self.session)
        else:
            t['result']={'status':'displayed','type':item['type'],'title':item['title']}
            t['event'].set()
        self._save()
        self.changed.emit()
        if self.manager.owner.sessionId==self.session:
            self.manager.owner.streamAdvanced.emit()

    @Slot(str)
    def _expire(self,token):
        t=self._tickets.pop(token,None)
        if t is None:return
        self.manager.update_waiting(self.session)
        self._drafts.pop(token,None)
        for r in self._rows:
            if r['token']==token:r['phase']='expired'
        t['event'].set()
        self.changed.emit()
        self._save()

    @Slot(str,'QVariantMap')
    def cacheDraft(self,token,values):
        if token in self._tickets and self.manager.owner.sessionId==self.session:
            self._drafts[token]=values

    @Slot(str,result='QVariantMap')
    def draft(self,token):
        return self._drafts.get(token,{})

    @Slot(str,result='QVariantMap')
    def viewState(self,token):
        return self._view_state.get(token,{})

    @Slot(str,'QVariantMap')
    def saveView(self,token,state):
        # Ephemeral only. Keep UI state out of tool receipts, credentials and persisted messages.
        if self.manager.closed.is_set() or self.manager.owner.sessionId!=self.session:return
        if not re.fullmatch('(?:[a-f0-9]{32}|text-[a-f0-9]{20})',token):return
        if len(state)<=5 and all(type(v) in (float,int,bool) and -1e12<=v<=1e12 for v in state.values()):
            if state:self._view_state[token]=dict(state)
            else:self._view_state.pop(token,None)

    @Slot(str,'QVariantMap',bool,result=str)
    def respond(self,token,values,skip):
        t=self._tickets.get(token)
        if not t or self.manager.owner.sessionId!=self.session or self.manager.closed.is_set() or t['cancel'].is_set():
            return '卡片已失效，未发送。'
        try:
            answer={} if skip else protocol.validate(t['spec'],values)
        except (ValueError,TypeError,OverflowError) as exc:
            return str(exc) if isinstance(exc,ValueError) else '输入值无效。'
        self._tickets.pop(token,None)
        self.manager.update_waiting(self.session)
        self._drafts.pop(token,None)
        result={'status':'skipped' if skip else 'submitted','answer':answer}
        for row in self._rows:
            if row['token']==token:
                row.update(phase='submitted',answer=describe(t['spec'],result))
        t['result']=result
        t['event'].set()
        self._save()
        self.changed.emit()
        return ''

    @Slot(str,int)
    def toggle(self,token,index):
        if self.manager.owner.sessionId!=self.session:return
        for item in self._rows:
            if item['token']==token and item['type']=='todo' and 0<=index<len(item['items']):
                checks=set(item.get('checked',[]))
                checks.symmetric_difference_update([index])
                item['checked']=sorted(checks)
                self._save()
                self.changed.emit()
                return


def describe(spec,result):
    if result['status']=='skipped':return '已跳过'
    a=result['answer']
    if spec['type']=='selection':
        return '、'.join(filter(None,[*a['options'],a['custom']]))
    if spec['type']=='diff':
        return '已接受提案，未写入文件' if a['accepted'] else '已拒绝提案'
    def render(value):
        if type(value) is bool:return '是' if value else '否'
        if isinstance(value,float) and value.is_integer():return str(int(value))
        return str(value)
    return '\n'.join(f['label']+'  '+render(a[f['name']]) for f in spec['fields'] if f['name'] in a) or '已提交'


class Cards(QObject):
    changed=Signal()
    def __init__(self,owner):
        super().__init__(owner)
        self.owner=owner
        self.closed=threading.Event()
        self.registered=False
        self.path=owner.store.folder/'conversation-cards'
        self._feeds=OrderedDict()
        self._calculator_cache=OrderedDict()
        self._checks={}
        self._tmp=tempfile.TemporaryDirectory(prefix='revon-card-',ignore_cleanup_errors=True)
        self._preview=Path(self._tmp.name)

    @Slot(str,str,result=QObject)
    def feed(self,session,turn):
        if not session or not re.fullmatch('[a-f0-9]{32}',turn):return None
        key=(session,turn)
        if key not in self._feeds:
            self._feeds[key]=TurnCards(self,session,turn)
        return self._feeds[key]

    def waiting(self,session):
        return any(feed._tickets for (sid,_),feed in self._feeds.items() if sid==session)

    def update_waiting(self,session):
        if self.closed.is_set():return
        for i,row in enumerate(self.owner._sessions.rows):
            if row.get('sessionId')==session and row.get('subtitle') in ('等待作答','生成中…'):
                self.owner._sessions.update(i,subtitle='等待作答' if self.waiting(session) else '生成中…')
                break

    def forget(self, session, removed, kept):
        """Discard withdrawn turns only after the shortened transcript was saved."""
        retain={m.work_turn for m in kept if m.role=='user'}
        turn=None
        failed=False
        for m in removed:
            if m.role=='user':
                turn=m.work_turn
                if not turn or turn in retain or not re.fullmatch('[a-f0-9]{32}',turn):
                    turn=None
                    continue
                feed=self._feeds.pop((session,turn),None)
                if feed:feed.deleteLater()
                try:(self.path/(_scope(session,turn)+'.json')).unlink(missing_ok=True)
                except OSError:failed=True
            elif turn and m.role=='assistant' and m.content:
                for spec in protocol.extract(m.content)['items']:
                    if spec['type']!='todo':continue
                    key=turn+':'+spec['token']
                    self._checks.pop((session,key),None)
                    try:(self.path/'checklists'/(_scope(session,key)+'.json')).unlink(missing_ok=True)
                    except OSError:failed=True
        return not failed

    @Slot(str,result='QVariantMap')
    def decode(self,text):
        return protocol.extract(text)

    @Slot(str,int,result='QVariantMap')
    def chartPage(self,text,page):
        try:
            return protocol.chart_page(text,page)
        except (ValueError,TypeError,ArithmeticError,RecursionError):
            return {'rows':[],'total':0,'first':0,'more':False,'page':0,'groups':0,'name':''}

    @Slot('QVariantMap','QVariantMap',result='QVariantMap')
    def compute(self,card,values):
        try:
            if card.get('type')=='calculator':
                key=protocol.delivery_key(card)
                if key not in self._calculator_cache:
                    self._calculator_cache[key]=protocol.normalize(card)
                    if len(self._calculator_cache)>16:self._calculator_cache.popitem(last=False)
                self._calculator_cache.move_to_end(key)
                return protocol.calculate(self._calculator_cache[key], values)
        except (ArithmeticError, ValueError, TypeError, KeyError, RecursionError):
            pass
        return {'value':None,'points':[]}

    @Slot(str,result='QVariantMap')
    def example(self,kind):
        templates={
            'selection':dict(title='希望从哪些方面展开？',multiple=True,allowCustom=True,
                             options=['原理与背景','具体实例','动手练习','常见误区']),
            'form':dict(title='设置一份学习计划',fields=[
                dict(name='topic',label='学习主题',type='text',required=True,default='微积分'),
                dict(name='level',label='基础',type='select',options=['入门','进阶','复习'],default='入门'),
                dict(name='minutes',label='每天时长（分钟）',type='slider',min=10,max=90,step=5,default=30),
                dict(name='exercise',label='包含练习题',type='checkbox',default=True)]),
            'calculator':dict(title='半径变化时，圆面积如何变化？',formula='pi*r^2',resultLabel='圆面积',unit='cm²',
                              fields=[dict(name='r',label='半径（cm）',type='slider',min=0,max=20,step=0.5,default=5)]),
            'progress':dict(title='整理调研材料',percent=60,description='正在核对来源与引用。对话里会另外显示真实执行状态。'),
            'todo':dict(title='本周学习清单',items=['阅读核心概念','独立完成两道练习','整理错题并复习']),
            'diff':dict(title='核对修改方案',name='total.py',before='def total(values):\n    return len(values)\n',
                        after='def total(values):\n    return sum(values)\n'),
            'chart':dict(title='每周学习时长',option={'tooltip':{'trigger':'axis'},'xAxis':{'type':'category','data':['周一','周二','周三','周四','周五']},
                        'yAxis':{'type':'value'},'series':[{'type':'bar','name':'分钟','data':[35,55,40,70,60]}]}),
            'file':dict(title='学习提纲',name='学习提纲.md',content='# 学习提纲\n\n1. 理解概念\n2. 动手练习\n3. 复盘改进\n'),
            'model':dict(title='调整当前模型',description='此处使用本机的真实模型与设置。'),
            'agent':dict(title='子 Agent 状态',description='运行中的协作任务会出现在对应回复下方。'),
            'artifact':dict(title='计数器',language='html',content='<body style="font:22px system-ui;text-align:center;padding:60px;color:#183e58"><h2>专注次数</h2><p id="n">0</p><button style="padding:10px 20px" onclick="n.textContent=+n.textContent+1">完成一次</button></body>')}
        if kind=='approval':
            return {'type':'approval','token':'demo-approval','phase':'display','title':'只有真实请求才能授权',
                    'description':'当权限策略要求确认时，Revon 会展示具体命令或文件差异。卡片里的文字、网页和示例不能发放权限。'}
        if kind not in templates:return {}
        return {**protocol.visual(protocol.normalize({'type':kind,**templates[kind]})),
                'token':'example-'+kind,'phase':'draft'}

    @Slot(str)
    def appendDraft(self,text):
        if self.owner.busy or not text or len(text)>12000:return
        self.owner.draft=(self.owner.draft.rstrip()+('\n' if self.owner.draft.strip() else '')+
                          '我的卡片回复\n'+str(redact(text)))
        self.owner.focusComposer.emit()

    @Slot('QVariantMap','QVariantMap',result=str)
    def compose(self,card,values):
        if self.owner.busy:return '请等待当前回复结束。'
        try:
            spec=protocol.normalize(card)
            result=protocol.validate(spec,values)
        except (TypeError,ValueError,OverflowError) as exc:
            return str(exc)[:140]
        prefix=self.owner.draft.rstrip()
        self.owner.draft=(prefix+'\n' if prefix else '')+'关于「'+spec['title']+'」的回答\n'+json.dumps(result,ensure_ascii=False)
        self.owner.focusComposer.emit()
        return ''

    @Slot(str,str,result='QVariantList')
    def checklist(self,session,token):
        if session!=self.owner.sessionId:return []
        if (session,token) not in self._checks and not self.owner.demo:
            values=SessionStore.read(self.path/'checklists'/(_scope(session,token)+'.json'),[])
            if isinstance(values,list):
                self._checks[session,token]=[i for i in values if type(i) is int and 0<=i<30]
        return self._checks.get((session,token),[])

    @Slot(str,str,'QVariantList')
    def check(self,session,token,values):
        if session==self.owner.sessionId and len(values)<=30 and all(type(n) is int and 0<=n<30 for n in values):
            self._checks[session,token]=list(values)
            if not self.owner.demo and not token.endswith(':example-todo'):
                try:SessionStore.atomic(self.path/'checklists'/(_scope(session,token)+'.json'),list(values))
                except OSError:pass

    @Slot(str,str,result=QUrl)
    def preview(self,name,content):
        try:
            spec=protocol.normalize(dict(type='file',name=name,content=content,title='preview'))
            suffix=Path(spec['name']).suffix
            if suffix.lower() in ('.csv','.yaml','.yml','.log'):suffix='.txt'
            path=self._preview/(_token()+suffix)
            path.write_text(spec['content'],encoding='utf8')
            return QUrl.fromLocalFile(str(path))
        except (OSError,ValueError,TypeError):
            return QUrl()

    @Slot(QUrl,str,str,str,result=bool)
    def save(self,url,kind,name,text):
        from .rich_view import local_path
        try:
            dest=local_path(url)
            if kind=='file':
                card=protocol.normalize(dict(type='file',title='export',name=name,content=text))
                raw=card['content'].encode('utf8')
                expected=Path(card['name']).suffix.lower()
            elif kind=='export':
                from .productivity_tools import attachment_path
                source=attachment_path(self.owner.store.folder,name)
                if source.resolve()==dest or source.stat().st_size>100*1024*1024:return False
                raw=source.read_bytes()
                expected=source.suffix.lower()
            else:return False
            if not expected or dest.suffix.lower()!=expected:return False
            f=QSaveFile(str(dest))
            if not f.open(QIODevice.OpenModeFlag.WriteOnly):return False
            return f.write(raw)==len(raw) and f.commit()
        except (ValueError,RuntimeError,OSError):
            return False

    def shutdown(self):
        self.closed.set()
        for feed in self._feeds.values():
            for token in list(feed._tickets):
                feed._expire(token)

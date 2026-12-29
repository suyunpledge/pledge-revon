"""Native settings library for the active author's session."""
from __future__ import annotations
import json
import threading
from PySide6.QtCore import QObject,Property,Signal,Slot,Qt,QUrl,QSaveFile,QIODevice

from . import writer_lore as lore
from . import writer_text
from .rich_view import local_path


class WriterLibrary(QObject):
    changed=Signal()
    published=Signal(str,str)
    _results=Signal(int,str,object,str)
    def __init__(self,studio):
        super().__init__(studio)
        self.studio=studio
        self.owner=studio.owner
        self.sid=''
        self._data=None
        self._error=''
        self._pending=''
        self._found=[]
        self._method=''
        self._searching=False
        self._serial=0
        self._inbound=None
        self.published.connect(self._on_published,Qt.QueuedConnection)
        self._results.connect(self._finish,Qt.QueuedConnection)

    pendingId=Property(str,lambda s:s._pending,notify=changed)
    error=Property(str,lambda s:s._error,notify=changed)
    categories=Property('QStringList',lambda s:list(lore.CATEGORIES),constant=True)
    hits=Property('QVariantList',lambda s:s._found,notify=changed)
    method=Property(str,lambda s:s._method,notify=changed)
    searching=Property(bool,lambda s:s._searching,notify=changed)

    def store(self):
        if not self.studio.enabled or self.sid!=self.owner.sessionId:
            raise ValueError('请先切换到该作品的写作助手。')
        return lore.Library(self.studio.folder,self.sid)

    def _fail(self,exc):
        self._error=str(exc) if isinstance(exc,ValueError) and str(exc) else '设定库读写失败，请核对数据与文件权限。'
        self.changed.emit()

    def _clear_search(self):
        self._serial+=1
        self._found=[]
        self._method=''
        self._searching=False

    def switch(self,active,sid):
        self._clear_search()
        self._data=self._inbound=None
        self.sid=sid if active else ''
        self._pending=self._error=''
        if active:
            try:
                self._pending=(self.store().read()['pending'] or {}).get('id','')
            except (ValueError,OSError) as e:self._fail(e)
        self.changed.emit()

    @Slot(str,str)
    def _on_published(self,sid,which):
        if sid==self.sid:
            self._pending=which
            self.changed.emit()

    def _loaded(self,d):
        self._data=d
        self._pending=(d['pending'] or {}).get('id','')
        self._error=''
        self._clear_search()
        self.changed.emit()
        return {**lore.summary(d),'session':self.sid}

    @Slot(result='QVariantMap')
    def load(self):
        try:return self._loaded(self.store().read())
        except (ValueError,OSError) as e:self._fail(e);return {}

    @Slot(str,result='QVariantMap')
    def get(self,key):
        if not self._data or self.sid!=self.owner.sessionId:return {}
        return next((row for row in self._data['docs'] if row['id']==key),{})

    @Slot(str,str,result='QStringList')
    def filterDocs(self,term,kind):
        if not self._data or self.sid!=self.owner.sessionId:return []
        q=lore.norm(term)
        return [r['id'] for r in self._data['docs'] if (not kind or r['kind']==kind) and
                (not q or any(q in lore.norm(r[k]) for k in ('name','kind','keywords','text')))]

    @Slot(str,str,str,'QVariantMap',result='QVariantMap')
    def change(self,sid,rev,action,raw):
        try:
            if not sid or self.sid!=sid:raise ValueError('已切换作品，请重新打开设定库。')
            if self.owner.busy:raise ValueError('本轮任务结束后可修改设定。')
            if action not in ('save','append','delete','settings','discard','merge'):raise ValueError('操作无效。')
            if action=='merge':
                if self._inbound is None:raise ValueError('请重新选择要导入的文件。')
                raw=self._inbound
            store=self.store()
            if not self.owner.demo and not self.owner._history:
                title=self.owner.title
                if not title or title=='新对话':
                    title=(raw.get('name') or '写作设定')[:36]
                self.owner._write_session([],title,self.owner._changes.entries)
                self.owner._title=title
                self.owner._refresh_sessions()
                self.owner.changed.emit()
            d=store.change(rev,action,raw)
            self._inbound=None
            return self._loaded(d)
        except (ValueError,KeyError,TypeError,OSError,OverflowError) as e:self._fail(e);return {}

    @Slot(QUrl,result='QVariantMap')
    def importFile(self,url):
        self._inbound=None
        try:
            self.store()
            p=local_path(url)
            ext=p.suffix.lower()
            if ext not in ('.md','.txt','.markdown','.json') or not p.is_file():raise ValueError('请选择 Markdown、TXT 或 JSON 文件。')
            if p.stat().st_size>(8000000 if ext=='.json' else 480000):raise ValueError('文件过大，请先分章导入。')
            text=p.read_text('utf-8-sig')
            if ext=='.json':
                source=json.loads(text)
                if not isinstance(source,dict):raise ValueError('JSON 文件格式无效。')
                if source.get('format')==lore.FORMAT:
                    rows=source.get('docs')
                    if not isinstance(rows,list) or len(rows)>lore.MAX_DOCS:raise ValueError('设定库条目数量无效。')
                    for row in rows:lore.entry(row)
                    lore.profile(source.get('profile',{}))
                    self._inbound=source
                    return {'type':'bundle','count':len(rows),'name':p.name}
                raw=source.get('settings',source)
                if isinstance(raw,dict) and set(raw).intersection(lore.PROFILE):
                    return {'type':'profile','profile':lore.profile(raw)}
                raise ValueError('请选择 Revon 导出的设定库或墨匠作品设置文件。')
            return {'type':'doc','name':p.stem[:100],'text':lore.clean(text,lore.MAX_SIZE,required=True),
                    'kind':'资料','keywords':'','mode':'auto','source':p.name[:140]}
        except UnicodeError:self._fail(ValueError('请选择 UTF-8 编码的文件。'))
        except (ValueError,TypeError,KeyError,OSError,RecursionError) as e:self._fail(e)
        return {}

    @Slot(QUrl,result=bool)
    def exportFile(self,url):
        try:
            p=local_path(url)
            if p.suffix.lower()!='.json':raise ValueError('请保留 .json 扩展名。')
            data=json.dumps(self.store().bundle(),ensure_ascii=False,indent=2).encode('utf8')
            out=QSaveFile(str(p))
            if not out.open(QIODevice.OpenModeFlag.WriteOnly) or out.write(data)!=len(data) or not out.commit():raise OSError()
            self._error=''
            self.changed.emit()
            return True
        except (ValueError,OSError) as e:self._fail(e);return False

    @Slot(str)
    def test(self,query):
        if self._searching or not query.strip():return
        try:store=self.store()
        except ValueError as e:self._fail(e);return
        self._clear_search()
        self._error=''
        self._searching=True
        self.changed.emit()
        serial=self._serial
        def work():
            try:
                hits,method=lore.search(store.read(),query[:600],manual=True)
            except (ValueError,OSError,KeyError,TypeError,ArithmeticError,RecursionError):
                hits,method=[],'检索失败，请核对设定库。'
            try:self._results.emit(serial,store.sid,hits,method)
            except RuntimeError:pass
        threading.Thread(target=work,name='revon-writer-search',daemon=True).start()

    @Slot(int,str,object,str)
    def _finish(self,serial,sid,hits,method):
        if self.sid==sid and self._serial==serial:
            self._found=hits
            self._method=method
            self._searching=False
            self.changed.emit()

    @Slot(str,int,int,result=bool)
    def distill(self,source,start,end):
        from .writer_tools import LORE,CONTEXT
        try:
            lib=self.store().read()
            d=self.studio.book().read()
            c=self.owner
            if source not in ('chat','body'):raise ValueError('请选择提炼来源。')
            if lib['pending']:raise ValueError('请先处理待入库建议。')
            if c.busy or not c.connected or c.demo or c._file_job:raise ValueError('请等待当前任务完成并检查模型连接。')
            enabled,allow=c.toolSettings.snapshot()
            if not enabled or not allow(LORE) or (source=='body' and not allow(CONTEXT)) or not c.tool_authorizer:
                raise ValueError('请在工具中启用写作助手的设定库工具，提炼正文还需启用读取稿件。')
            a=b=0
            if source=='body':
                a,b=writer_text.offsets(d['body'],start,end)
                if a==b:a,b=0,len(d['body'])
                if not d['body'][a:b].strip():raise ValueError('请先填写正文。')
                if b-a>12000:raise ValueError('提炼正文时最多处理 12000 字，请先选中需要的部分。')
            elif not any(m.role=='user' and m.content for m in c._history):raise ValueError('本会话尚无可提炼的对话。')
            self.studio.focus=dict(action='lore',span=(a,b),selection=source=='body',source=source,rev=d['rev'],libraryRev=lib['rev'])
            request='请从'+('最近讨论' if source=='chat' else '写作台选中的原文')+'中提炼已确定的设定，整理成一份待我核对的设定条目。不要添加推测。'
            self._error=''
            try:c._send_message(request,[],clear_composer=False)
            finally:self.studio.focus=None
            if not c.busy:raise ValueError(c.error or '提炼未启动。')
            return True
        except (ValueError,TypeError,KeyError,OSError) as e:self._fail(e);return False

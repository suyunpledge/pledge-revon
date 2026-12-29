"""Native author controls. Only an explicit author action accepts a change or exports a file."""
from __future__ import annotations
import tempfile
import time
from pathlib import Path
from PySide6.QtCore import QObject, Property, Signal, Slot, QUrl, QIODevice, QSaveFile, Qt

from revon.agent_templates import writer_role
from .writer_book import Book, fields, preview
from . import writer_text as prose, writer_tools as tools

ACTIONS={
    'polish':('replace','润色，保留原意与个人表达，去掉空话，保留事实、限定词和引文'),
    'shorten':('replace','压缩文字，优先删冗余和重复，保留关键细节与事实'),
    'expand':('replace','扩写，补足逻辑与场景细节。非虚构文本不虚构证据、引文或数字'),
    'append':('append','接着文末续写一段，沿用人物、时间、视角、文风和未完成线索，仅提交续文'),
    'plan':('plan','按读者、目标和材料拟分节大纲，每节有写作目的。虚构类可附人物及待处理伏笔'),
    'draft':('replace','依据标题、大纲和写作要求起草正文，材料不足时保留占位提示'),
    'custom':('replace','按我的补充要求修改，未指定的内容保持原样'),
}


class WriterStudio(QObject):
    changed=Signal()
    published=Signal(str,str)
    def __init__(self,owner):
        super().__init__(owner)
        self.owner=owner
        self.focus=None
        self._tmp=tempfile.TemporaryDirectory(ignore_cleanup_errors=True) if owner.demo else None
        self.folder=Path(self._tmp.name) if self._tmp else owner.store.folder
        self._session=''
        self._pending=''
        self._error=''
        self._active=False
        from .writer_library import WriterLibrary
        self._library=WriterLibrary(self)
        owner.templates.changed.connect(self.sync)
        owner.changed.connect(self.sync)
        self.published.connect(self._published,Qt.QueuedConnection)
        self.sync()

    enabled=Property(bool,lambda s:s._active,notify=changed)
    library=Property(QObject,lambda s:s._library,constant=True)
    pendingId=Property(str,lambda s:s._pending,notify=changed)
    error=Property(str,lambda s:s._error,notify=changed)

    def book(self):
        if not self._active or not writer_role(self.owner.templates.active()) or self._session!=self.owner.sessionId:
            raise ValueError('请先进入对应会话的写作助手。')
        return Book(self.folder,self._session)

    def _error_out(self,e):
        self._error=str(e) if isinstance(e,ValueError) else '本地读写失败，请检查空间和文件权限。'
        self.changed.emit()

    def sync(self):
        active=writer_role(self.owner.templates.active())
        sid=self.owner.sessionId
        if (self._active,self._session)==(active,sid):return
        self._active,self._session=active,sid
        self._library.switch(active,sid)
        self._error=self._pending=''
        if active:
            try:self._pending=(self.book().read()['pending'] or {}).get('id','')
            except (ValueError,OSError) as exc:self._error_out(exc)
        self.changed.emit()

    @Slot(str,str)
    def _published(self,sid,proposal):
        if self.enabled and sid==self._session:
            try:self._pending=(self.book().read()['pending'] or {}).get('id','')
            except (ValueError,OSError) as exc:self._error_out(exc)
            self.changed.emit()

    @Slot(result='QVariantMap')
    def load(self):
        try:
            d=self.book().read()
            history=[dict(id=x['id'],label=x['label'],stamp=time.strftime('%m-%d %H:%M',time.localtime(x['time'])),
                          chars=len(x['doc']['body'])) for x in d['history']]
            self._pending=(d['pending'] or {}).get('id','')
            self._error=''
            self.changed.emit()
            return dict(**fields(d),rev=d['rev'],pending=preview(d),history=history,session=self._session)
        except (ValueError,KeyError,TypeError,OSError,OverflowError) as e:self._error_out(e);return {}

    @Slot(str,str,'QVariantMap',bool,result=str)
    def save(self,sid,rev,values,manual):
        try:
            if self._session!=sid:raise ValueError('会话已切换，修改未写入。')
            book=self.book()
            if self.owner.busy:raise ValueError('请等待本次生成结束。')
            d=book.save(rev,values,label='手动存档' if manual else None)
            if not self.owner.demo and not self.owner._history and d['rev']!='new':
                title=d['title'].strip()[:36] or next((x[:36] for x in d['body'].splitlines() if x.strip()),'写作草稿')
                self.owner._write_session([],title,self.owner._changes.entries)
                self.owner._title=title
                self.owner._refresh_sessions()
                self.owner.changed.emit()
            self._error=''
            self.changed.emit()
            return d['rev']
        except (ValueError,KeyError,TypeError,OSError) as e:self._error_out(e);return ''

    @Slot(str,int,str,result='QVariantMap')
    def analyze(self,body,goal,notes):
        if not self.enabled:return {}
        if len(body)>180000:return {'words':0,'issues':[],'headings':[],'threads':[]}
        return prose.inspect(body,goal,notes)

    def valid(self,focus):
        try:
            d=self.book().read()
            a,b=focus['span']
            return (focus['action'] in ('plan','replace','append','lore') and d['rev']==focus['rev']
                    and type(a) is int and type(b) is int and 0<=a<=b<=len(d['body'])
                    and (focus['action']!='replace' or b-a<=12000))
        except (ValueError,KeyError,TypeError,OSError):return False

    @Slot(str,str,int,int,str,result=bool)
    def launch(self,rev,action,start,end,custom):
        try:
            c=self.owner
            d=self.book().read()
            if action not in ACTIONS:raise ValueError('请选择写作操作。')
            if d['pending'] or d['rev']!=rev:raise ValueError('请先核对当前建议与稿件版本。')
            if c.busy or c.demo or not c.connected or c._file_job:raise ValueError('请在模型连接就绪且当前任务结束后再试。')
            kind,request=ACTIONS[action]
            enabled,allow=c.toolSettings.snapshot()
            target=tools.PLAN if kind=='plan' else tools.PROPOSE
            if not enabled or not allow(tools.CONTEXT) or not allow(target) or c.tool_authorizer is None:
                raise ValueError('请在工具的「写作助手」分组中开启读取稿件与提交建议工具。')
            a,b=prose.offsets(d['body'],start,end)
            selected=a<b and kind=='replace'
            if not selected:a,b=0,len(d['body'])
            if kind=='replace' and b-a>12000:raise ValueError('单次改写最多 12000 字，请选中一段再修改。')
            if action in ('polish','shorten','expand','append') and not d['body'].strip():
                raise ValueError('请先写入或导入一段正文。')
            if action=='custom' and not custom.strip():raise ValueError('请输入修改要求。')
            if not d['body'].strip() and not any(d[k].strip() for k in ('title','outline','notes','style')) and not custom.strip():
                raise ValueError('请先填写题目，或在补充要求里描述主题。')
            scope='选段' if selected else '全文' if kind=='replace' and d['body'] else '稿件'
            prompt='请在写作台'+({'选段':'对选段进行','全文':'对全文进行','稿件':''}[scope])+request+'。'
            if custom.strip():prompt+='\n补充要求：'+custom.strip()[:600]
            self.focus=dict(rev=rev,action=kind,span=(a,b),selection=selected)
            self._error=''
            try:c._send_message(prompt,[],clear_composer=False)
            finally:self.focus=None
            if not c.busy:raise ValueError(c.error or '任务未能启动。')
            return True
        except (ValueError,KeyError,TypeError,OSError) as e:self._error_out(e);return False

    @Slot(str,bool,result=bool)
    def decide(self,which,accept):
        try:
            if self.owner.busy:raise ValueError('请等待本轮生成完成。')
            d=self.book().decide(which,accept)
            self._pending=self._error=''
            if accept and not self.owner._history and not self.owner.demo:
                name=d['title'][:36] or '写作草稿'
                self.owner._write_session([],name,self.owner._changes.entries)
                self.owner._title=name
                self.owner._refresh_sessions()
                self.owner.changed.emit()
            self.changed.emit()
            return True
        except (ValueError,OSError,KeyError,TypeError) as e:self._error_out(e);return False

    @Slot(str,str,result=bool)
    def restore(self,rev,which):
        try:
            if self.owner.busy:raise ValueError('请等待本轮生成完成。')
            self._pending=self.book().restore(rev,which)['id']
            self.changed.emit()
            return True
        except (ValueError,OSError,KeyError,TypeError) as e:self._error_out(e);return False

    @Slot(str,result=bool)
    def collect(self,body):
        try:
            book=self.book()
            d=book.read()
            if self.owner.busy or not body.strip():raise ValueError('请等待回复完成后再收录。')
            p=book.propose(d['rev'],'append' if d['body'] else 'replace','收录正文',text=body)
            if not self.owner._history and not self.owner.demo:
                name=d['title'][:36] or '写作草稿'
                self.owner._write_session([],name,self.owner._changes.entries)
                self.owner._title=name
                self.owner._refresh_sessions()
                self.owner.changed.emit()
            self._pending=p['id']
            self._error=''
            self.changed.emit()
            return True
        except (ValueError,OSError,KeyError,TypeError) as e:self._error_out(e);return False

    @Slot(QUrl,result=bool)
    def importText(self,url):
        try:
            from .rich_view import local_path
            p=local_path(url)
            if p.suffix.lower() not in ('.txt','.md','.markdown') or not p.is_file() or p.stat().st_size>720000:
                raise ValueError('请选择不超过 18 万字的 UTF-8 Markdown 或 TXT 文稿。')
            return self.collect(p.read_text(encoding='utf-8-sig'))
        except UnicodeError:self._error_out(ValueError('文件不是有效的 UTF-8 文本。'));return False
        except (ValueError,OSError) as e:self._error_out(e);return False

    @Slot(QUrl,str,result=bool)
    def exportText(self,url,body):
        try:
            from .rich_view import local_path
            p=local_path(url)
            if not self.enabled or p.suffix.lower() not in ('.txt','.md','.markdown'):
                raise ValueError('请使用 .md 或 .txt 扩展名。')
            if not body.strip():raise ValueError('当前没有可导出的正文。')
            raw=body.encode('utf8')
            out=QSaveFile(str(p))
            if not out.open(QIODevice.OpenModeFlag.WriteOnly) or out.write(raw)!=len(raw) or not out.commit():raise OSError()
            self._error=''
            self.changed.emit()
            return True
        except (ValueError,OSError) as e:self._error_out(e);return False

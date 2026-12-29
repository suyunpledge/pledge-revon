"""User-initiated OpenMAIC generation. This endpoint is not an agent tool."""
import json
import re
import threading
import time
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urljoin, urlsplit
from urllib.request import Request

from PySide6.QtCore import QObject, Property, Signal, Slot, QUrl
from PySide6.QtGui import QDesktopServices
from revon.http_transport import open_response, RequestCancelled
from revon.secrets import redact
from .store import SessionStore

ORIGIN='https://open.maic.chat'
_ID = re.compile(r'[A-Za-z0-9_-]{1,128}')


def poll_url(path):
    if not isinstance(path,str) or not path or len(path)>512:
        raise ValueError('缺少有效的 OpenMAIC 查询地址。')
    parts=urlsplit(urljoin(ORIGIN+'/',path))
    if (parts.scheme!='https' or parts.netloc!='open.maic.chat' or parts.query or parts.fragment
            or not re.fullmatch(r'/api/(?:generate-classroom|jobs)/[A-Za-z0-9_-]{1,128}',parts.path)):
        raise ValueError('OpenMAIC 返回了非预期的查询地址。')
    return ORIGIN+parts.path


def link(value):
    if not isinstance(value,str) or not _ID.fullmatch(value):
        raise ValueError('OpenMAIC 没有返回有效课堂编号。')
    return ORIGIN+'/classroom/'+value


def request_json(url, payload, cancel):
    data=None if payload is None else json.dumps(payload,ensure_ascii=False).encode('utf8')
    req=Request(url,data=data,headers={'Content-Type':'application/json','Accept':'application/json'})
    with open_response(req,timeout=25,cancel_event=cancel) as response:
        raw=response.read(256001)
    if len(raw)>256000:
        raise ValueError('OpenMAIC 响应过大。')
    try:
        info=json.loads(raw)
    except (ValueError,UnicodeError) as exc:
        raise ValueError('未收到 OpenMAIC 的课堂状态。') from exc
    if not isinstance(info,dict):
        raise ValueError('OpenMAIC 响应格式异常。')
    return info


def generate(topic, cancel, notify, *, resume='', transport=request_json, interval=5, budget=600):
    """A failed poll or timeout must never resubmit the original job."""
    if cancel.is_set():
        raise RequestCancelled()
    if resume:
        poll=poll_url(resume)
    else:
        if not topic.strip() or len(topic)>500 or redact(topic)!=topic or 'SECRET_REF' in topic:
            raise ValueError('请只填写公开的学习主题，不要包含凭据。')
        submit=transport(ORIGIN+'/api/generate-classroom',{'requirement':topic.strip(),'language':'zh-CN',
                       'enableImageGeneration':False,'enableVideoGeneration':False,'enableTTS':False},cancel)
        poll=poll_url(submit.get('pollUrl'))
    notify({'topic':topic,'poll':poll,'status':'正在生成在线课堂…'})
    deadline=time.monotonic()+budget
    while time.monotonic()<deadline:
        if cancel.is_set():
            raise RequestCancelled()
        state=transport(poll,None,cancel)
        if state.get('status')=='succeeded':
            result=state.get('result')
            key=result.get('classroomId') if isinstance(result,dict) else None
            link(key)
            return {'topic':topic,'id':key,'status':'在线课堂已生成'}
        if state.get('status')=='failed':
            return {'topic':topic,'status':'OpenMAIC 未能生成本课，请检查服务可用性。'}
        if cancel.wait(interval):
            raise RequestCancelled()
    return {'topic':topic,'poll':poll,'status':'还在生成，可以稍后查询。'}


class OnlineClass(QObject):
    changed=Signal()
    _delivery=Signal(str,object,bool)

    def __init__(self, classroom):
        super().__init__(classroom)
        self.host=classroom
        self._cancel=None
        self._scope=''
        self._row={}
        self._active=''
        self._delivery.connect(self._receive)

    busy=Property(bool,lambda self:self._cancel is not None,notify=changed)
    state=Property('QVariantMap',lambda self:self._row,notify=changed)

    def _file(self,scope):
        return self.host.notebook().root/('online-'+scope+'.json')

    def refresh(self):
        scope=self.host.notebook().scope if self.host.enabled else ''
        if scope==self._scope:
            return
        self._scope=scope
        row=SessionStore.read(self._file(scope),{}) if scope else {}
        self._row=row if isinstance(row,dict) else {}
        if self._row.get('poll') and self._active!=scope:
            self._row['status']='已有在线任务，可继续查询。'
        self.changed.emit()

    @Slot(str)
    def submit(self,topic):
        # This slot is called only by the explicitly labelled confirmation button.
        self._start(topic,'')

    @Slot()
    def resume(self):
        if self._row.get('poll'):
            self._start(self._row.get('topic',''),self._row['poll'])

    def _start(self,topic,resume):
        if self.busy or not self.host.enabled or not self._scope:
            return
        if self.host.owner.demo:
            self._row={'status':'预览模式不发送在线请求。'}
            self.changed.emit()
            return
        cancel=self._cancel=threading.Event()
        scope=self._active=self._scope
        self._row={'topic':topic,'status':'正在连接 OpenMAIC…','poll':resume}
        self.changed.emit()
        def run():
            previous={'topic':topic,'poll':resume}
            def update(row):
                previous.update(row)
                self._delivery.emit(scope,row,False)
            try:
                end=generate(topic,cancel,update,resume=resume)
            except RequestCancelled:
                end={**previous,'status':'已停止等待。已提交的任务可能仍在服务端运行。'}
            except HTTPError as exc:
                end={**previous,'status':f'OpenMAIC 返回 HTTP {exc.code}。若服务要求登录或邀请码，可改用当前模型。'}
            except ValueError as exc:
                end={**previous,'status':str(exc)[:140]}
            except (OSError, HTTPException,RuntimeError,RecursionError):
                end={**previous,'status':'未取回在线结果，请检查网络。不会自动重新提交。'}
            try:
                self._delivery.emit(scope,end,True)
            except RuntimeError:
                pass
        threading.Thread(target=run,daemon=True,name='Revon-OpenMAIC').start()

    @Slot(str,object,bool)
    def _receive(self,scope,row,done):
        if self._active!=scope:
            return
        if done:
            self._active=''
            self._cancel=None
        if row.get('poll') or row.get('id') or done:
            try:
                SessionStore.atomic(self._file(scope),row)
            except OSError:
                row={**row,'status':row['status']+' 本机未能保存状态。'}
        if self._scope==scope:
            self._row=row
        self.changed.emit()

    @Slot()
    def stop(self):
        if self._cancel:
            self._cancel.set()

    @Slot()
    def openClass(self):
        if self.host.enabled and self._row.get('id'):
            try:
                if QDesktopServices.openUrl(QUrl(link(self._row['id']))):
                    return
            except ValueError:
                pass
            self._row['status']='未能打开在线课堂。'
            self.changed.emit()

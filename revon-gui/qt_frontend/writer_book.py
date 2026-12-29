"""One local manuscript per conversation. Only native review can commit a proposal."""
from __future__ import annotations
from contextlib import contextmanager
import hashlib
import difflib
import html
import json
from pathlib import Path
import threading
import time
import uuid

from PySide6.QtCore import QLockFile, QIODevice, QSaveFile
from . import writer_text as prose

LIMITS={'title':120,'genre':48,'reader':200,'style':600,'locked':500,'outline':18000,'notes':20000,'body':180000}
FIELDS=(*LIMITS,'goal')
_LOCK=threading.RLock()
MAX_HISTORY=12


def uid():
    return uuid.uuid4().hex


def empty():
    return {**dict.fromkeys(LIMITS,''),'goal':0,'rev':'new','history':[],'pending':None}


def checked(key,value):
    if key=='goal':
        if type(value) is not int or not 0<=value<=500000:raise ValueError('目标字数应在 0 到 500000 之间。')
    elif key not in LIMITS or not isinstance(value,str) or '\0' in value or len(value)>LIMITS[key]:
        raise ValueError(f'字段 {key} 格式无效或超过 {LIMITS.get(key,0)} 字。')
    return value


def fields(d):
    return {k:checked(k,d[k]) for k in FIELDS}


def previous(doc, label):
    return {'id':uid(),'time':int(time.time()),'label':label,'doc':fields(doc)}


def checkpoint(doc,label):
    history=doc['history']
    snap=previous(doc,label)
    if not history or history[0]['doc']!=snap['doc']:
        history.insert(0,snap)
        del history[MAX_HISTORY:]


def materialize(doc,p):
    if p['base']!=doc['rev']:raise ValueError('原稿已更新，请根据新版重新生成。')
    if p['kind']=='restore':
        return fields(p['patch'])
    nxt=fields(doc)
    if p['kind']=='plan':
        nxt.update(p['patch'])
    else:
        a,b=p['start'],p['end']
        if not 0<=a<=b<=len(doc['body']):raise ValueError('选区无效。')
        nxt['body']=doc['body'][:a]+p['text']+doc['body'][b:]
        if p.get('title') and not doc['title']:nxt['title']=p['title']
    return fields(nxt)


def highlights(a,b):
    # Only escaped text and our own markup. Bound the cost of comparing long books.
    if not a or not b or len(a)+len(b)>14000:return '',''
    left=[];right=[]
    def part(t,color):
        t=html.escape(t).replace('\n','<br>')
        return f'<span style="background-color:{color}">{t}</span>' if color else t
    for op,i,j,u,v in difflib.SequenceMatcher(None,a,b).get_opcodes():
        left.append(part(a[i:j],'#693d4c' if op!='equal' else None))
        right.append(part(b[u:v],'#18584f' if op!='equal' else None))
    return ''.join(left),''.join(right)


def preview(doc):
    p=doc['pending']
    if not p:return {}
    after=materialize(doc,p)
    kind=p['kind']
    if kind=='plan':
        def show(d):
            return '\n\n'.join(line for line in [d['title'],d['outline'],d['notes']] if line)
        before,new=show(doc),show(after)
    elif kind=='restore':
        before,new=doc['body'],after['body']
    else:
        before,new=doc['body'][p['start']:p['end']],p['text']
    risks=prose.changes(before,new,doc['locked'])
    if kind=='restore':
        changed=[k for k in FIELDS if k!='body' and after[k]!=doc[k]]
        if changed:risks.insert(0,'此版本同时恢复标题、写作要求、大纲和设定。')
    left,right=highlights(before,new)
    return dict(id=p['id'],kind=kind,label=p['label'],reason=p['reason'],before=before,after=new,left=left,right=right,
                original=prose.count(before),revised=prose.count(new),warnings=risks)


class Book:
    def __init__(self,folder,sid):
        self.sid=sid
        self.path=Path(folder)/'writing'/(hashlib.sha256(sid.encode()).hexdigest()+'.json')

    @contextmanager
    def write(self):
        with _LOCK:
            self.path.parent.mkdir(exist_ok=True,parents=True)
            lock=QLockFile(str(self.path)+'.lock')
            if not lock.tryLock(1200):raise ValueError('稿件正在由其他窗口保存，请稍后重试。')
            try:
                yield
            finally:
                lock.unlock()

    def read(self):
        with _LOCK:
            if self.path.is_symlink():raise ValueError('不支持以链接作为稿件。')
            if not self.path.exists():return empty()
            try:
                if self.path.stat().st_size>24*1024*1024:raise ValueError()
                d=json.loads(self.path.read_text('utf8'))
                if not isinstance(d,dict) or not isinstance(d['rev'],str) or not isinstance(d['history'],list):raise ValueError()
                fields(d)
                if d['pending'] is not None and not isinstance(d['pending'],dict):raise ValueError()
                for row in d['history']:fields(row['doc'])
                return d
            except (ValueError,TypeError,KeyError,RecursionError):
                raise ValueError('本地稿件无法读取，已保留原文件。') from None

    def _commit(self,d):
        data=json.dumps(d,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode('utf8')
        if len(data)>24*1024*1024:raise ValueError('稿件版本占用过大，请先另存为。')
        out=QSaveFile(str(self.path))
        if not out.open(QIODevice.OpenModeFlag.WriteOnly) or out.write(data)!=len(data) or not out.commit():
            raise OSError('无法保存本地稿件。')

    def save(self,rev,values,*,label=None):
        with self.write():
            doc=self.read()
            if rev!=doc['rev']:raise ValueError('其他窗口已更新稿件，请先另存当前内容。')
            updated=fields(values)
            if doc['pending'] and updated!=fields(doc):raise ValueError('有待处理的建议，请先确认或放弃。')
            if updated!=fields(doc):
                if (doc['body'] or doc['notes'] or doc['outline']) and (
                        not doc['history'] or time.time()-doc['history'][0]['time']>180):
                    checkpoint(doc,'编辑前')
                doc.update(updated,rev=uid())
            elif not label:return doc
            if label:checkpoint(doc,label)
            self._commit(doc)
            return doc

    def propose(self,rev,kind,label,*,text='',span=None,reason='',title='',patch=None,cancel=None):
        with self.write():
            doc=self.read()
            if rev!=doc['rev']:raise ValueError('原稿已更新，请重新读取写作台。')
            if kind not in ('replace','append','plan','restore'):raise ValueError('建议类型无效。')
            p=dict(base=rev,kind=kind,label=label,reason=reason)
            if kind in ('plan','restore'):
                if not isinstance(patch,dict) or (kind=='plan' and set(patch)-{'outline','notes','title'}):
                    raise ValueError('大纲字段无效。')
                p['patch']=patch
            else:
                a,b=span if span is not None else (0,len(doc['body']))
                if kind=='append':
                    a=b=len(doc['body'])
                    if a and not doc['body'].endswith('\n\n'):
                        text=('\n' if doc['body'].endswith('\n') else '\n\n')+text.lstrip('\n')
                p.update(text=text,start=a,end=b,title=title)
            current=doc['pending']
            if current:
                if {k:v for k,v in current.items() if k!='id'}==p:return current
                raise ValueError('写作台已有待审稿，请先让用户接受或放弃。')
            if materialize(doc,p)==fields(doc):raise ValueError('和当前稿件相同，没有产生新改动。')
            p['id']=uid()
            doc['pending']=p
            if cancel and cancel.is_set():raise ValueError('本轮已取消。')
            self._commit(doc)
            return p

    def restore(self,rev,which):
        doc=self.read()
        row=next((x for x in doc['history'] if x['id']==which),None)
        if not row:raise ValueError('该版本已不存在。')
        return self.propose(rev,'restore','恢复历史版本',patch=row['doc'],reason=row['label'])

    def decide(self,which,accept):
        with self.write():
            doc=self.read()
            p=doc['pending']
            if not p or which!=p['id']:raise ValueError('此建议已处理或已失效。')
            if accept:
                updated=materialize(doc,p)
                checkpoint(doc,p['label']+'前')
                doc.update(updated,rev=uid())
            doc['pending']=None
            self._commit(doc)
            return doc

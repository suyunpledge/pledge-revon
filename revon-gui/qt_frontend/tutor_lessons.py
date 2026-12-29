"""Declarative lessons, local grading and spaced review. No generated code is executed."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import re
import threading
import time

from revon.secrets import redact
from .store import SessionStore

CREATE = 'keystone_tutor_lesson'
PROGRESS = 'keystone_tutor_progress'
LABELS = {'tutor_lesson':'制作互动课堂', 'tutor_progress':'查看本课进度'}
_LOCK = threading.RLock()
_KEY = re.compile('[0-9a-f]{24}')
DAY = 86400


def _string(limit):
    return {'type':'string','minLength':1,'maxLength':limit}


def _obj(fields, required=()):
    return {'type':'object','properties':fields,'required':list(required),'additionalProperties':False}


_CURVE = _obj({**{k:{'type':'number','minimum':-100,'maximum':100} for k in ('a','b','c')},
               'nonnegative':{'type':'boolean','description':'路程或时长等非负自变量请设为 true。'}}, ('a','b','c'))
_CARD = _obj({
    'title':_string(48), 'question':_string(320),
    'concept':{**_string(380),'description':'课前知识卡。用一个直觉或相似场景教会一个概念，不泄露本题答案。'},
    'steps':{'type':'array','minItems':1,'maxItems':6,
             'description':'可选私教白板。每步板书一条关系或示例，另给口语讲述，不提前揭晓测验答案。',
             'items':_obj({'board':_string(260),'say':_string(320)},('board','say'))},
    'choices':{'type':'array','minItems':2,'maxItems':4,'items':_string(120)},
    'answer':{'type':'string','enum':['A','B','C','D']}, 'hint':_string(240),
    'explanation':_string(750),
    'board':{**_string(600),'description':'可选小黑板，公式、代码或分步示例。作答后展示。'},
    'curve':{**_CURVE,'description':'仅用于函数演示，y = ax² + bx + c，x 在 -5 到 5 之间可拖动。'},
    'source':{**_string(180),'description':'教材名和页码或已核对的出处，没有来源就省略。'}
}, ('title','question','choices','answer','hint','explanation'))
_LESSON = _obj({'title':_string(60),'goal':_string(180),
                'cards':{'type':'array','minItems':1,'maxItems':8,'items':_CARD}},
               ('title','goal','cards'))


def catalog():
    specs = {
        CREATE: ('制作一堂供学生在 Revon 直接作答的互动课。一般 3–5 节，每节一个单选问题，用 A 至 D 标明正确答案。'
                 '选项不写字母，提示只搭桥，讲解给出推理。单次提交完整课，成功后请学生点击进入，勿在回复泄题。',_LESSON),
        PROGRESS: ('仅查看当前对话选中的课堂、当前问题、已掌握和待复习节点；按需要帮助学生，不会替学生作答。',_obj({})),
    }
    return {name:({'type':'function','function':{'name':name,'description':desc,'parameters':params}},
                  ('tutor',name)) for name,(desc,params) in specs.items()}


def _validate(value, schema, at='课件'):
    kind = schema['type']
    if kind == 'object':
        if not isinstance(value,dict) or set(value)-schema['properties'].keys():
            raise ValueError(f'{at} 必须是指定字段组成的对象。')
        for key in schema['required']:
            if key not in value:
                raise ValueError(f'{at} 缺少 {key}。')
        return {k:_validate(v,schema['properties'][k],at+'.'+k) for k,v in value.items()}
    if kind == 'array':
        if not isinstance(value,list) or not schema['minItems']<=len(value)<=schema['maxItems']:
            raise ValueError(f"{at} 需要 {schema['minItems']} 至 {schema['maxItems']} 项。")
        return [_validate(v,schema['items'],f'{at}[{i}]') for i,v in enumerate(value)]
    if kind == 'boolean':
        if type(value) is not bool:
            raise ValueError('nonnegative 必须是布尔值。')
        return value
    if kind == 'number':
        if type(value) not in (int,float) or not -100 <= value <= 100:
            raise ValueError('曲线系数必须是 -100 至 100 的有限数值。')
        return value
    if not isinstance(value,str) or not value.strip() or len(value)>schema.get('maxLength',1) or '\0' in value:
        raise ValueError(f'{at} 需要有效的短文本。')
    value=value.strip()
    if 'enum' in schema and value not in schema['enum']:
        raise ValueError(f'{at} 必须填 A、B、C 或 D。')
    return value


def validate_lesson(args):
    lesson = _validate(args,_LESSON)
    for i,card in enumerate(lesson['cards'],1):
        options = card['choices']
        if len({s.casefold() for s in options}) != len(options) or card['answer'] not in 'ABCD'[:len(options)]:
            raise ValueError(f'第 {i} 节选项重复或答案超出选项范围。')
    return lesson


def _digest(text):
    return hashlib.sha256(text.encode('utf8')).hexdigest()[:24]


def _summary(course, now):
    states = course['states']
    return dict(id=course['id'],title=course['title'],goal=course['goal'],total=len(states),
                done=sum(s.get('correct',False) for s in states),
                wrong=sum(bool(s.get('wrong') and not s.get('correct')) for s in states),
                due=sum(bool(s.get('next') and s['next']<=now) for s in states),
                updated=course.get('updated',0), position=course['position'])


def grade(state, correct, index, now):
    """First success schedules tomorrow. A successful due review extends the interval."""
    if state.get('correct') and state.get('next',0)>now:
        return False
    state.update(attempts=state.get('attempts',0)+1, picked=index, correct=correct)
    if not correct:
        state.update(wrong=state.get('wrong',0)+1, streak=0, days=0, next=now, hinted=True)
        return True
    streak = state.get('streak',0)+1
    factor = state.get('factor',2.5)
    factor = max(1.3, factor - .22) if state.get('hinted') else min(3.0,factor+.1)
    days = 1 if streak==1 else 6 if streak==2 else min(365,round(state.get('days',1)*factor))
    state.update(streak=streak, days=days, next=now+DAY*days, factor=factor, hinted=False, revealed=True)
    return True


class Notebook:
    """Course files are local to this Revon profile. Model access is bound to a conversation."""
    def __init__(self,folder,sid):
        self.root=Path(folder)/'classroom'
        self.scope=_digest(sid)
        self.pointer=self.root/('current-'+self.scope+'.json')

    def _path(self,key):
        if not isinstance(key,str) or not _KEY.fullmatch(key):
            raise ValueError('无效的课程编号。')
        path=self.root/('lesson-'+key+'.json')
        if path.is_symlink():
            raise ValueError('课件路径不可用。')
        return path

    def load(self,key):
        with _LOCK:
            path=self._path(key)
            if not path.is_file() or path.stat().st_size>200000:
                raise ValueError('未找到可读取的课件。')
            course=SessionStore.read(path,None)
            if not isinstance(course,dict) or course.get('id')!=key:
                raise ValueError('课件记录损坏。')
            validate_lesson({k:course.get(k) for k in ('title','goal','cards')})
            states=course.get('states')
            if (not isinstance(states,list) or len(states)!=len(course['cards'])
                or not all(isinstance(s,dict) for s in states) or type(course.get('position')) is not int
                or not 0<=course['position']<len(states)):
                raise ValueError('学习进度记录异常。')
            for s in states:
                for field in ('attempts','wrong','picked','streak','days'):
                    if field in s and (type(s[field]) is not int or not -1<=s[field]<=1000000):
                        raise ValueError('学习进度记录异常。')
                if (any(type(s[k]) is not bool for k in ('correct','hinted','revealed') if k in s)
                        or not isinstance(s.get('note',''),str)
                        or type(s.get('next',0)) not in (int,float) or not 0<=s.get('next',0)<=4102444800
                        or type(s.get('factor',2.5)) not in (int,float) or not 1<=s.get('factor',2.5)<=4):
                    raise ValueError('学习进度记录异常。')
            return course

    def current(self):
        with _LOCK:
            key=SessionStore.read(self.pointer,None)
            return self.load(key) if key else None

    def select(self,key):
        with _LOCK:
            course=self.load(key)
            SessionStore.atomic(self.pointer,key)
            return course

    def create(self,lesson):
        lesson=validate_lesson(redact(lesson))
        key=_digest(self.scope+json.dumps(lesson,ensure_ascii=False,sort_keys=True))
        with _LOCK:
            path=self._path(key)
            if not path.exists():
                course=dict(lesson,id=key,owner=self.scope,updated=time.time(),position=0,
                            states=[{} for _ in lesson['cards']])
                SessionStore.atomic(path,course)
            return self.select(key)

    def library(self):
        """UI only: a user can explicitly resume a lesson from another conversation."""
        rows=[]
        with _LOCK:
            for p in self.root.glob('lesson-*.json'):
                try:
                    course=self.load(p.stem[7:])
                    rows.append(_summary(course,time.time()))
                except (ValueError,TypeError,KeyError,OSError):
                    continue
        return sorted(rows,key=lambda r:r['updated'],reverse=True)

    def act(self,key,position,action,value=None,now=None):
        now=time.time() if now is None else now
        with _LOCK:
            course=self.load(key)
            if not 0<=position<len(course['cards']):
                raise ValueError('课节不存在。')
            card=course['cards'][position]
            state=course['states'][position]
            if action=='answer':
                if type(value) is not int or not 0<=value<len(card['choices']):
                    raise ValueError('请选择本题的一个选项。')
                if not state.get('revealed'):
                    grade(state, 'ABCD'[value]==card['answer'], value, now)
            elif action=='hint':
                state['hinted']=True
            elif action=='explain':
                state.update(hinted=True,revealed=True)
            elif action=='retry':
                if not state.get('correct') or state.get('next',0)<=now:
                    state.update(picked=-1, revealed=False, hinted=False, correct=False)
            elif action=='note':
                if not isinstance(value,str) or len(value)>1800:
                    raise ValueError('每节笔记最多 1800 字。')
                state['note']=value
            elif action!='go':
                raise ValueError('不支持的课堂操作。')
            course.update(position=position, updated=now)
            SessionStore.atomic(self._path(key),course)
            return course

    def progress(self):
        course=self.current()
        if not course:
            return {'state':'当前对话还没有选中的课。'}
        now=time.time()
        idx=course['position']
        card=course['cards'][idx]
        state=course['states'][idx]
        return {**_summary(course,now),'current':card['title'], 'question':card['question'],
                'attempts':state.get('attempts',0),'correct':state.get('correct',False),
                'review':[c['title'] for c,s in zip(course['cards'],course['states'])
                          if s.get('next') and s['next']<=now]}


def call(book,name,args,cancel,notify):
    try:
        if cancel.is_set():
            raise ValueError('课堂操作已取消。')
        meta={'execution_state':'completed'}
        if name==CREATE:
            course=book.create(args)
            info=_summary(course,time.time())
            meta['lesson_id']=course['id']
            meta['lesson_title']=course['title']
            notify(book.scope,course['id'])
            info['action']='课件已在本机保存。请学生点击「进入课堂」逐题作答。'
        elif name==PROGRESS and args=={}:
            info=book.progress()
        else:
            raise ValueError('无效的课堂工具或参数。')
        return {'ok':True,'content':json.dumps(info,ensure_ascii=False),'meta':meta}
    except (ValueError,TypeError,KeyError,OverflowError,OSError) as exc:
        return {'ok':False,'error':str(exc) if isinstance(exc,ValueError) else '未能保存或读取课件，请检查本机存储。',
                'meta':{'execution_state':'not_started'}}


def bind(connection,controller):
    from revon.agent_templates import tutor_role
    if not tutor_role(controller.templates.active()):
        return connection
    tools,dispatch=connection
    book=controller.classroom.notebook()
    notify=controller.classroom.published.emit
    def route(target,args,cancel):
        if isinstance(target,tuple) and len(target)==2 and target[0]=='tutor':
            return call(book,target[1],args,cancel,notify)
        return dispatch(target,args,cancel)
    return {**tools,**catalog()},route

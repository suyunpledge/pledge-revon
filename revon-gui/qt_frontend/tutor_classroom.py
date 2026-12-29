"""UI state for the Learning Assistant. Publishing and grading use separate entry points."""
from pathlib import Path
import tempfile
import time

from PySide6.QtCore import QObject, Property, Signal, Slot, Qt
from revon.agent_templates import tutor_role
from .tutor_lessons import Notebook, CREATE, _summary
from .tutor_online import OnlineClass
from .tutor_coach import AuroraCoach, plan

SAMPLE = {
    'title':'从打车计费看一次函数',
    'goal':'从起步价和每公里单价，读懂直线的截距和斜率。',
    'cards':[
        {'title':'起点在哪里', 'concept':'把总价分成两部分。一部分只收一次，另一部分随路程增加。先想一想，如果车轮还没转动，哪一部分已经存在？',
         'question':'一次行程的费用是 6 元基础费，另加每公里 2 元。还没出发时，计价器显示多少元？',
         'choices':['0 元','6 元','8 元'],'answer':'B','hint':'把路程设为 0，再看哪部分费用仍然存在。',
         'explanation':'基础费与路程无关。图像经过 (0, 6)，这里的 6 就是纵截距。',
         'board':'费用 = 基础费 + 单价 × 路程\ny = 6 + 2x\nx = 0 时，y = 6','curve':{'nonnegative':True,'a':0,'b':2,'c':6}},
        {'title':'每多走一公里', 'concept':'斜率描述变化的速度。比较两段行程时，可以先看里程差，再看这个差值对应多少费用。',
         'question':'同一套计价规则下，行程从 2 公里变成 5 公里，费用增加多少元？',
         'choices':['3 元','6 元','10 元','16 元'],'answer':'B','hint':'只比较两次行程的差，基础费会抵消。',
         'explanation':'增加 3 公里，每公里 2 元，多付 6 元。每增加一个单位的路程，费用增加 2，这就是斜率。',
         'board':'y(5) − y(2) = (6 + 2 × 5) − (6 + 2 × 2)\n               = 2 × (5 − 2) = 6','curve':{'nonnegative':True,'a':0,'b':2,'c':6}},
        {'title':'换一个场景', 'concept':'一次函数也能描述按时计费。把横轴换成时间，再把之前的两类费用放回各自的位置。',
         'question':'租单车要先付 4 元，之后每小时收 3 元。骑行 x 小时，总费用 y 应该怎样表示？',
         'choices':['y = 4x + 3','y = 7x','y = 3x + 4'],'answer':'C','hint':'哪一个数随时间累加？哪一个只收一次？',
         'explanation':'按小时收取的 3 元是斜率，只付一次的 4 元是截距。遇到新问题时，先找固定量，再找单位变化量。',
         'board':'y = kx + b\nk 是每个单位的变化量，b 是 x = 0 时的值。','curve':{'nonnegative':True,'a':0,'b':3,'c':4}},
    ]
}


# Extra spoken/board pairs for the offline lesson live outside SAMPLE so that
# the content-addressed IDs of existing courses and their notes stay stable.
_SAMPLE_BOARD = (
    (('把总价分成两部分。\n\n车费  =  固定费用  +  随路程变化的费用',
      '想象你刚坐上出租车。车还没动，计价器上就有了一个数字。先找出这个不随路程变化的量。'),
     ('如果路程增加 1 公里……\n\n基础费不变，里程费多 2 元。',
      '现在车开起来了。每走一公里，只有里程费变化。你觉得哪个数决定了直线的起点？')),
    (('比较两次行程\n\n第 1 次    2 公里\n第 2 次    5 公里',
      '这两次坐车都要付同样的基础费。计算差价时，它会发生什么变化？'),
     ('每公里单价  ×  里程差  =  费用差',
      '先把两次路程相减，再乘单价。试着解释为什么这里可以不再加基础费。')),
    (('换成租车计时\n\n公里数  →  小时数\n每公里单价  →  每小时租金',
      '换一个场景试一试。横轴现在表示时间，哪笔费用仍然只付一次？'),
     ('总费用  =  每小时租金 × 时间  +  固定费用',
      '把每小时累加的部分和固定部分分别写出来。想一想，哪个量对应直线的斜率？')),
)


class TutorClassroom(QObject):
    changed=Signal()
    published=Signal(str,str)
    showLesson=Signal()
    showCoach=Signal()
    def __init__(self,owner):
        super().__init__(owner)
        self.owner=owner
        self._scratch=tempfile.TemporaryDirectory(prefix='tutor-preview-',ignore_cleanup_errors=True) if owner.demo else None
        self._folder=Path(self._scratch.name) if self._scratch else owner.store.folder
        self._course=None
        self._scope=''
        self._error=''
        self._waiting=''
        self._arrived=''
        self._online=OnlineClass(self)
        self._coaching=False
        self._coach=AuroraCoach(self)
        self.published.connect(self._published,Qt.QueuedConnection)
        owner.changed.connect(self._sync)
        owner.templates.changed.connect(self._sync)
        self._sync()

    def notebook(self):
        return Notebook(self._folder,self.owner.sessionId)

    def coaching_card(self,index):
        card=self._course['cards'][index]
        if self._course['cards']==SAMPLE['cards']:
            return {**card,'steps':[{'board':b,'say':s} for b,s in _SAMPLE_BOARD[index]]}
        return card

    enabled=Property(bool,lambda s:tutor_role(s.owner.templates.active()),notify=changed)
    online=Property(QObject,lambda s:s._online,constant=True)
    coach=Property(QObject,lambda s:s._coach,constant=True)
    error=Property(str,lambda s:s._error,notify=changed)
    course=Property('QVariantMap',lambda s:s._view(),notify=changed)

    def _view(self):
        if not self._course or not self.enabled:
            return {}
        course=self._course
        now=time.time()
        p=course['position']
        current=course['cards'][p]
        state=dict(course['states'][p])
        outlines=[]
        for i,(card,st) in enumerate(zip(course['cards'],course['states'])):
            due=bool(st.get('next') and st['next']<=now)
            outlines.append({'index':i,'title':card['title'],'done':bool(st.get('correct')),
                             'wrong':bool(st.get('wrong') and not st.get('correct')),'due':due,
                             'date':time.strftime('%m 月 %d 日',time.localtime(st['next'])) if st.get('next') else ''})
        return {**_summary(course,now),'card':current,'state':state,'outline':outlines,
                'answerIndex':'ABCD'.index(current['answer']) if state.get('revealed') else -1}

    @Slot()
    def _sync(self):
        scope=self.notebook().scope if self.enabled else ''
        if scope!=self._scope:
            self._scope=scope
            self._waiting=self._arrived=''
            self._coaching=False
            self._online.refresh()
            self.refresh()
        elif self._waiting and not self.owner.busy:
            open_ready=self._arrived==scope
            self._waiting=self._arrived=''
            to_coach=self._coaching
            self._coaching=False
            if open_ready:
                (self.showCoach if to_coach else self.showLesson).emit()

    @Slot(str,str)
    def _published(self,scope,key):
        if scope!=self._scope or not self.enabled:
            return
        self.refresh()
        if self._waiting==scope:
            self._arrived=scope
            self._sync()

    @Slot()
    def refresh(self):
        self._error=''
        self._course=None
        if self.enabled:
            try:
                self._course=self.notebook().current()
            except (OSError,ValueError):
                self._error='未能打开上次课件，可从课程列表选择其他课程。'
        self.changed.emit()

    @Slot(result='QVariantList')
    def lessons(self):
        if not self.enabled:
            return []
        try:
            return self.notebook().library()
        except OSError:
            self._error='未能读取本机课程列表。'
            self.changed.emit()
            return []

    def _update(self,change):
        if not self.enabled:
            return False
        self._error=''
        try:
            self._course=change(self.notebook())
        except (OSError,ValueError,KeyError,IndexError,TypeError) as exc:
            self._error=str(exc) if isinstance(exc,ValueError) else '未能更新本课进度。'
        self.changed.emit()
        return not self._error

    @Slot(str,result=bool)
    def choose(self,key):
        return self._update(lambda book:book.select(key))

    @Slot(result=bool)
    def sample(self):
        return self._update(lambda book:book.create(SAMPLE))

    def _act(self,action,value=None,position=None):
        course=self._course
        if not course:
            return False
        p=course['position'] if position is None else position
        return self._update(lambda book:book.act(course['id'],p,action,value))

    @Slot(int)
    def go(self,index):
        self._act('go',position=index)

    @Slot(int)
    def answer(self,index):
        self._act('answer',index)

    @Slot(str)
    def action(self,name):
        if name in ('hint','explain','retry'):
            self._act(name)

    @Slot(str,result=bool)
    def note(self,text):
        return self._act('note',text)

    @Slot(str,int,int,result=bool)
    def create(self,topic,level,count):
        return self._create(topic,level,count)

    @Slot(str,int,int,int,int,str,result=bool)
    def createCoaching(self,topic,level,goal,style,count,prior):
        try:
            custom=plan(topic,level,goal,style,count,prior)
        except ValueError as exc:
            self._error=str(exc)
            self.changed.emit()
            return False
        return self._create(topic,level,count,custom)

    def _create(self,topic,level,count,custom=''):
        if not self.enabled or self.owner.busy:
            return False
        enabled,allowed=self.owner.toolSettings.snapshot()
        self._error=''
        if not 1<=len(topic.strip())<=300 or not 0<=level<=2 or count not in (1,3,5):
            self._error='请填写 1 到 300 字的学习主题。'
        elif not enabled or not allowed(CREATE) or not self.owner.tool_authorizer:
            self._error='请在工具面板启用「制作互动课堂」。'
        elif not self.owner.connected or self.owner.demo:
            self._error='还未连接模型。可以先体验示例课，或连接后再生成。'
        if self._error:
            self.changed.emit()
            return False
        targets=('从零开始，先给直观情境','已有基础，重点练迁移','考前复习，针对易错点')
        prompt=(f'请为我制作一堂互动课「{topic.strip()}」。\n{targets[level]}，共 {count} 节，每节一道单选题。'
                '请直接用 keystone_tutor_lesson 提交整堂课。每节用 concept 知识卡讲一个概念，再出题，提供不泄题的提示、推理和简洁板书。'
                '请在课件保存后告诉我如何进入课堂，不要在聊天中贴出答案。')
        self._coaching=bool(custom)
        if custom:
            prompt=custom
        self._waiting=self._scope
        self._arrived=''
        self.owner._send_message(prompt,[],clear_composer=False)
        if not self.owner.busy:
            self._waiting=''
            self._error=self.owner.error or '暂时无法生成，请稍后重试。'
            self.changed.emit()
            return False
        return True

    @Slot()
    def ask(self):
        if not self.enabled or not self._course or self.owner.busy:
            return
        course=self._course
        p=course['position']
        step=course['cards'][p]
        picked=course['states'][p].get('picked',-1)
        text=f'关于《{course["title"]}》第 {p+1} 节的「{step["question"]}」'
        if 0<=picked<len(step['choices']):
            text+='，我选了「'+step['choices'][picked]+'」'
        self.owner.draft=(self.owner.draft.rstrip()+('\n' if self.owner.draft.strip() else '')+
                          text+'。请换一个例子引导我，一次只问一个问题，先别直接告诉我答案。')
        self.owner.focusComposer.emit()

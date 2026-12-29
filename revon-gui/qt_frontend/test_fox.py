"""Local tests for the private tutor. Model responses are deterministic and never posted."""
import copy, json, threading, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from qt_frontend._test_app import APP
from qt_frontend.controller import ChatController
from qt_frontend.tutor_lessons import validate_lesson, Notebook
from qt_frontend.tutor_classroom import SAMPLE
from qt_frontend.tutor_coach import beats, plan, feedback_lines
from qt_frontend import tutor_voice
from qt_frontend.test_backend import until
from revon_client import RevonGatewayClient, CompletionResult


class CoachTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        c=self.c=ChatController(self.root)
        c.templates.select('tutor')
        c.classroom.sample()
        self.coach=c.classroom.coach
        c.draft='draft'
    def tearDown(self):
        self.c.shutdown()
        self.c.deleteLater()
        APP.processEvents()

    def attach(self,stream):
        self.c._connected=True
        self.c._model='local-test'
        self.c._models=['local-test']
        self.c._gateway='http://127.0.0.1:1'
        client=RevonGatewayClient(self.c._gateway)
        client.list_tools=lambda **kw:self.fail('feedback must not fetch tools')
        client.stream_chat=stream
        self.c._client=client

    def test_steps_are_optional_and_bounded(self):
        data=copy.deepcopy(SAMPLE)
        step={'board':'2x + 6','say':'The constant is six.'}
        data['cards'][0]['steps']=[step]
        self.assertEqual(validate_lesson(data)['cards'][0]['steps'],[step])
        for bad in ([{'say':'no board'}],[{**step,'js':'x'}],[],[step]*7,[dict(step,say=' ')]):
            data['cards'][0]['steps']=bad
            with self.assertRaises(ValueError):validate_lesson(data)

    def test_legacy_steps_hide_answer_until_reveal(self):
        card={'question':'problem','concept':'one。two。','explanation':'secret','hint':'clue','board':'1\n2'}
        initial=beats(card,{})
        self.assertEqual([s['board'] for s in initial],['one。','two。','problem'])
        self.assertNotIn('secret',str(initial))
        self.assertEqual(beats(card,{'hinted':True})[-1]['board'],'clue')
        revealed=beats(card,{'revealed':True})
        self.assertEqual(revealed[-1]['board'],'1\n2')
        self.assertIn('secret',str(revealed))

    def test_no_mutation_of_legacy_sample_or_grade(self):
        source=self.c.classroom.notebook().current()
        self.assertNotIn('steps',source['cards'][0])
        self.assertIn('固定费用',self.coach.steps[0]['board'])
        self.coach.go(1)
        self.c.classroom.go(1)
        self.assertEqual(self.coach.position,0)
        self.c.classroom.go(0)
        self.assertEqual(self.coach.position,1)
        self.coach.go(10000)
        self.assertEqual(self.coach.position,1)
        self.assertEqual(self.c.classroom.notebook().current()['states'],source['states'])

    def test_prep_profile(self):
        text=plan('导数',1,2,2,3,'会求斜率')
        for s in ['Aurora','导数','小挑战','复习备考','会求斜率','steps']: self.assertIn(s,text)
        for args in (('',1,0,0,3,''),('a',3,0,0,1,''),('x',0,0,0,6,''),('x',0,0,0,1,'a'*401)):
            with self.assertRaises(ValueError):plan(*args)

    def test_quotation_must_be_in_original(self):
        rows=feedback_lines('讲清了｜原句｜理由\n需修正｜虚构引文｜修正建议\n还缺少｜单位\n追问｜距离呢？','这是原句')
        self.assertEqual(rows[0]['quote'],'原句')
        self.assertFalse(rows[1]['quote'])
        self.assertIn('单位',rows[2]['text'])
        self.assertEqual(feedback_lines('plain reply','x')[0]['text'],'plain reply')

    def test_no_hidden_student_data_forwarded(self):
        self.c.classroom.note('only-local')
        self.attach(lambda *a,**kw:self.fail('must not send'))
        for args in [('ask','question','unrelated'),('retell','',''),('ask','SECRET_REF',''),('ask','a'*1201,''),('other','x','')]:
            self.assertFalse(self.coach.submit(*args))
        self.assertFalse(self.c._history)
        self.assertEqual(self.c.draft,'draft')

    def test_work_and_chat_ask_no_tools(self):
        self.c.classroom.note('very-private-note')
        rows=[]
        def stream(messages,tools,**kw):
            rows.append((messages,tools))
            return CompletionResult('解答｜先看固定费用。\n追问｜多走一公里呢？')
        self.attach(stream)
        for mode in ['work','chat']:
            self.c.setConversationMode(mode)
            self.assertTrue(self.coach.submit('ask','为什么？','固定费用'))
            until(lambda:not self.c.busy and not self.coach.waiting)
            self.assertFalse(self.c.error,self.c.error)
            self.assertFalse(rows[-1][1])
            self.assertIn('Aurora',rows[-1][0][0].content)
            self.assertNotIn('very-private-note',str(rows[-1]))
            self.assertNotIn('draft',str([x.content for x in rows[-1][0]]))
            self.assertEqual(self.coach.history[0]['quote'],'固定费用')
            self.assertEqual(self.c.draft,'draft')
        self.assertEqual(len(self.coach.history),2)
        self.assertEqual(self.c.classroom.course['done'],0)
        self.assertNotIn('为什么',str(self.c.classroom.notebook().progress()))

    def test_feedback_does_not_follow_session_switch(self):
        old=self.c.sessionId
        key=self.c.classroom.course['id']
        self.attach(lambda *args,**kw:CompletionResult('讲清了｜我的话｜继续。'))
        self.assertTrue(self.coach.submit('retell','我的话',''))
        self.c.newSession()
        self.c.classroom.choose(key)
        until(lambda:not self.c.anyBusy and not self.coach._pending)
        self.assertFalse(self.coach.history)
        self.c.selectSession(old)
        APP.processEvents()
        self.assertEqual(self.coach.history[0]['message'],'我的话')

    def test_role_leave_and_voice_cancel(self):
        self.assertFalse(self.coach.voice.talking)
        class Proc:
            killed=False
            def poll(self):return None
            def kill(self):self.killed=True
            def wait(self,timeout):return 0
        proc=Proc()
        with patch.object(tutor_voice,'launch',return_value=proc) as launch:
            self.coach.voice.speak('2 + 3',7)
            self.assertTrue(self.coach.voice.talking)
            launch.assert_called_once_with('2 + 3',4)
            self.c.templates.select('scientist')
            self.assertTrue(proc.killed)
            self.assertFalse(self.coach.voice.talking)
            self.assertFalse(self.coach.steps or self.coach.history)
            self.assertFalse(self.coach.submit('retell','a',''))

    def test_cancel_or_missing_model(self):
        self.assertFalse(self.coach.submit('retell','my try',''))
        self.assertFalse(self.coach.history)
        self.assertTrue(self.coach.error)
        self.assertFalse(self.coach.instruction)
        self.assertFalse(self.c.classroom.createCoaching('主题',1,1,1,3,''))
        self.assertFalse(self.c.busy)

    def test_history_bounded_and_private(self):
        key=self.coach._key
        for i in range(8):
            self.coach._write(key,entry=dict(kind='retell',message=str(i),reply='解答｜feedback',quote='',step=0))
        self.coach._refresh_history()
        self.assertEqual([x['message'] for x in self.coach.history],['7','6','5','4'])
        self.c.classroom.go(1)
        self.assertEqual(self.coach.history,[])
        self.c.classroom.go(0)
        self.assertEqual(len(self.coach.history),4)
        self.assertEqual(self.c.classroom.course['done'],0)

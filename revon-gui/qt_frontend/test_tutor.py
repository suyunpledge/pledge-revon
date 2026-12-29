"""Offline regression tests for the Learning Assistant integration."""
import copy, json, tempfile, threading
from pathlib import Path
import unittest
from unittest.mock import patch
from qt_frontend._test_app import APP
from qt_frontend import tutor_lessons as t, tutor_online as online
from qt_frontend.tutor_classroom import SAMPLE
from qt_frontend.controller import ChatController
from qt_frontend.permissions import authorize
from qt_frontend.conversation import tool_schemas, preview_receipt
from revon.agent_templates import get_template,known_tools,TUTOR_TOOLS,load_templates
from revon.http_transport import RequestCancelled


class Classroom(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.book=t.Notebook(self.root,'A')
        self.cancel=threading.Event()
        self.events=[]
    def call(self,name,args):
        return t.call(self.book,name,args,self.cancel,lambda *a:self.events.append(a))
    def make(self,demo=False):
        c=ChatController(self.root,demo=demo)
        self.addCleanup(self.close,c)
        return c
    @staticmethod
    def close(c):
        c.shutdown()
        c.deleteLater()
        APP.processEvents()

    def test_builtin_scope(self):
        role=get_template('tutor')
        self.assertEqual(role.name,'学习助手')
        self.assertFalse(role.policy_warnings())
        self.assertTrue(set(role.expose)<=known_tools())
        for key in TUTOR_TOOLS:
            self.assertTrue(role.tool_allowed('keystone_'+key))
            for item in load_templates()[0]:
                if item.id!='tutor':
                    self.assertFalse(item.tool_allowed('keystone_'+key),item.id)
        self.assertFalse(role.tool_allowed('keystone_shell_exec'))
        self.assertFalse(role.tool_allowed('keystone_delete_file'))

    def test_authorization(self):
        role=get_template('tutor')
        for n in TUTOR_TOOLS:
            authorize('sandbox',self.root,n,{},lambda *_:self.fail('unexpected'),template=role)
            for other in [None,get_template('scientist'),get_template('writer')]:
                with self.assertRaises(PermissionError):
                    authorize('full',self.root,n,{},lambda *_:True,template=other)
        with self.assertRaises(PermissionError):
            authorize('manual',self.root,t.CREATE,SAMPLE,lambda *_:False,template=role)
        with self.assertRaises(PermissionError):
            authorize('full',self.root,'keystone_write_file',{'path':'../escape'},lambda *_:True,template=role)

    def test_gateway_cannot_spoof_classroom(self):
        names=['tutor_lesson','tutor_progress',t.PROGRESS,t.CREATE]
        forged=[{'type':'function','function':{'name':n}} for n in names]
        self.assertFalse(tool_schemas(forged,{}))
        self.assertFalse(tool_schemas([], {t.CREATE:(forged[-1],('service',t.CREATE))}))
        self.assertEqual(len(tool_schemas(forged,t.catalog())),2)

    def test_lesson_ids_and_compact_receipts(self):
        reply=self.call(t.CREATE,SAMPLE)
        self.assertTrue(reply['ok'])
        self.assertNotIn('explanation',reply['content'])
        self.assertNotIn('answer',reply['content'])
        card=preview_receipt(t.CREATE,reply)
        self.assertEqual(card['lessonTitle'],SAMPLE['title'])
        self.assertEqual(card['lessonId'],self.book.current()['id'])
        self.assertEqual(self.events,[(self.book.scope,card['lessonId'])])
        self.assertIn('question',json.loads(self.call(t.PROGRESS,{})['content']))

    def test_validation(self):
        for change in (dict(answer='D'),dict(answer=''),dict(choices=['A','a']),
                       dict(curve={'a':1,'b':2,'c':float('nan')}),dict(curve={'a':0,'b':1,'c':0,'nonnegative':1}),
                       dict(choices=[]),dict(question=''),dict(script='not permitted'),dict(board='x'*601)):
            bad=copy.deepcopy(SAMPLE)
            bad['cards'][0].update(change)
            self.assertFalse(self.call(t.CREATE,bad)['ok'],change)
        self.assertFalse(self.call(t.CREATE,{**SAMPLE,'cards':SAMPLE['cards']*3})['ok'])
        self.assertFalse(self.call(t.PROGRESS,{'id':'A'})['ok'])
        self.assertFalse(self.book.current())

    def test_local_grading_review_and_notes(self):
        key=self.book.create(SAMPLE)['id']
        self.book.act(key,0,'answer',0,now=1)
        self.assertEqual(self.book.progress()['wrong'],1)
        self.assertTrue(self.book.current()['states'][0]['hinted'])
        self.book.act(key,0,'explain',now=2)
        self.book.act(key,0,'answer',1,now=3)
        self.assertFalse(self.book.current()['states'][0]['correct'])
        self.book.act(key,0,'retry',now=4)
        self.book.act(key,0,'answer',1,now=5)
        state=self.book.current()['states'][0]
        self.assertEqual(state['next'],5+t.DAY)
        self.book.act(key,0,'answer',1,now=100)
        self.assertEqual(self.book.current()['states'][0],state)
        self.book.act(key,0,'retry',now=5+t.DAY)
        self.book.act(key,0,'answer',1,now=5+t.DAY)
        self.assertEqual(self.book.current()['states'][0]['days'],6)
        self.book.act(key,0,'note','private note',now=5+t.DAY)
        self.assertNotIn('private note',json.dumps(self.book.progress()))
        self.book.act(key,1,'go')
        other=t.Notebook(self.root,'A')
        self.assertEqual(other.current()['position'],1)
        self.assertEqual(other.current()['states'][0]['note'],'private note')
        self.assertEqual(other.create(SAMPLE)['states'][0]['days'],6)

    def test_session_isolation_explicit_resume(self):
        key=self.book.create(SAMPLE)['id']
        new=t.Notebook(self.root,'B')
        self.assertNotIn('title',new.progress())
        self.assertEqual(new.library()[0]['id'],key)
        new.select(key)
        self.assertEqual(new.progress()['title'],SAMPLE['title'])
        self.assertRaises(ValueError,new.select,'../../password')
        self.assertRaises(ValueError,new.act,key,0,'answer',True)
        self.assertRaises(ValueError,new.act,key,8,'go')

    def test_cancelled(self):
        self.cancel.set()
        self.assertFalse(self.call(t.CREATE,SAMPLE)['ok'])
        self.assertFalse(self.book.current())

    def test_duplicate_role_and_tool_switches(self):
        c=self.make()
        self.assertFalse(c.classroom.enabled)
        c.templates.select('tutor')
        self.assertTrue(c.classroom.enabled)
        copy_id=c.templates.duplicate('tutor')
        c.templates.select(copy_id)
        self.assertTrue(c.classroom.enabled)
        for mode in ('work','chat'):
            c.setConversationMode(mode)
            if mode=='chat':
                self.assertFalse(c.classroom.enabled)
                self.assertNotIn(copy_id,[r['id'] for r in c.templates.rows])
                c.templates.select('tutor')
            self.assertEqual(len([r for r in c.toolSettings.rows if r['category']=='AI 课堂']),2)
            c.toolSettings.setTool(t.CREATE,False)
            self.assertFalse(c.toolSettings.snapshot()[1](t.CREATE))
            self.assertFalse(c.classroom.create('fractions',0,3))
            c.toolSettings.setTool(t.CREATE,True)
            self.assertTrue(c.toolSettings.snapshot()[1](t.CREATE))
        c.setConversationMode('work')
        c.templates.select('scientist')
        self.assertFalse(c.classroom.enabled)
        self.assertFalse(c.toolSettings.snapshot()[1](t.PROGRESS))
        self.assertFalse(any(r['category']=='AI 课堂' for r in c.toolSettings.rows))

    def test_draft_and_role_change(self):
        c=self.make()
        c.templates.select('tutor')
        c.draft='not yet sent'
        self.assertTrue(c.classroom.sample())
        c.classroom.answer(0)
        c.classroom.ask()
        self.assertTrue(c.draft.startswith('not yet sent'))
        self.assertIn('0 元',c.draft)
        self.assertNotIn('explanation',c.draft)
        c.templates.select('reviewer')
        self.assertEqual(c.classroom.course,{})
        self.assertFalse(c.classroom.sample())
        self.assertEqual(c.classroom.lessons(),[])
        c.templates.select('tutor')
        self.assertTrue(c.classroom.course['wrong'])

    def test_demo_no_profile_writes_and_no_cloud(self):
        c=self.make(True)
        c.templates.select('tutor')
        self.assertTrue(c.classroom.sample())
        self.assertFalse((c.store.folder/'classroom').exists())
        with patch.object(online,'generate') as submit:
            c.classroom.online.submit('A')
            self.assertFalse(c.classroom.online.busy)
            submit.assert_not_called()

    def test_background_session_keeps_its_own_lesson(self):
        c=self.make()
        c.templates.select('tutor')
        tools,dispatch=t.bind(({},None),c)
        previous=c.classroom.notebook()
        c.newSession()
        reply=dispatch(tools[t.CREATE][1],SAMPLE,self.cancel)
        self.assertTrue(reply['ok'])
        APP.processEvents()
        self.assertFalse(c.classroom.course)
        self.assertEqual(previous.current()['title'],SAMPLE['title'])
        self.assertNotIn('title',json.loads(t.call(c.classroom.notebook(),t.PROGRESS,{},self.cancel,lambda *_:None)['content']))

    def test_corrupt_course_is_not_loaded(self):
        key=self.book.create(SAMPLE)['id']
        path=self.book._path(key)
        raw=json.loads(path.read_bytes())
        raw['states'][0]={'next':'invalid'}
        path.write_text(json.dumps(raw),encoding='utf8')
        self.assertFalse(self.call(t.PROGRESS,{})['ok'])
        self.assertEqual(self.book.library(),[])


class Online(unittest.TestCase):
    def test_only_public_fields_fixed_host(self):
        calls=[]
        results=iter([{'pollUrl':'/api/generate-classroom/job-1'}, {'status':'processing'},
                      {'status':'succeeded','result':{'classroomId':'example-1','url':'https://not-the-service.invalid'}}])
        def transport(url,data,cancel):calls.append((url,data));return next(results)
        result=online.generate('模拟课程',threading.Event(),lambda _:None,transport=transport,interval=0)
        self.assertEqual(online.link(result['id']),'https://open.maic.chat/classroom/example-1')
        self.assertEqual(calls[0][1],{'requirement':'模拟课程','language':'zh-CN','enableImageGeneration':False,'enableVideoGeneration':False,'enableTTS':False})
        self.assertTrue(all(url.startswith(online.ORIGIN+'/api/') for url,_ in calls))
        self.assertEqual([data for _,data in calls[1:]],[None,None])

    def test_timeout_resume_never_reposts(self):
        rows=[]
        task=online.generate('example',threading.Event(),rows.append,transport=lambda *_:{'pollUrl':'/api/jobs/abc'},budget=0)
        self.assertTrue(rows)
        def poll(url,data,cancel):
            self.assertIsNone(data)
            return {'status':'succeeded','result':{'classroomId':'x'}}
        result=online.generate('example',threading.Event(),rows.append,resume=task['poll'],transport=poll)
        self.assertEqual(result['id'],'x')

    def test_no_cross_origin_or_untrusted_result(self):
        for url in ('http://open.maic.chat/api/jobs/abc','//fake.invalid/api/jobs/a','https://open.maic.chat.evil.invalid/api/jobs/a','/private','/api/jobs/abc?secret=x',''):
            self.assertRaises(ValueError,online.poll_url,url)
        for bad in ('../test','','a/b','//not-a-host'):
            self.assertRaises(ValueError,online.link,bad)
        self.assertRaises(ValueError,online.generate,'SECRET_REF',threading.Event(),lambda _:None,transport=lambda *_:self.fail())

    def test_stop(self):
        cancel=threading.Event()
        cancel.set()
        self.assertRaises(RequestCancelled,online.generate,'example',cancel,lambda _:None,transport=lambda *_:self.fail())

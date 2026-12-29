"""Isolated desktop card contracts with no model vendor, subprocess command or user data."""
import json, io, threading, tempfile, time, sys
import unittest
from unittest.mock import patch
from pathlib import Path
from PySide6.QtCore import QUrl
from qt_frontend._test_app import APP
from qt_frontend.controller import ChatController
from qt_frontend import card_protocol as cp, card_review, card_agents, conversation
from qt_frontend.test_backend import until
from qt_frontend.chat_cards import Cards
from revon_client import ChatMessage, CompletionResult, RevonGatewayClient
from revon.agent_templates import get_template, AgentTemplate
import sub_agent as team


class CardTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.home=Path(temp.name)
        self.c=ChatController(self.home)
        self.c.cards.registered=True
        self.c._prompt_hint.start=lambda *_a,**_kw:None
        self.addCleanup(self.cleanup)
        self.feed=self.c.cards.feed(self.c.sessionId,'a'*32)
        self.cancel=self.feed.new_cancel()
        self.select={'type':'selection','title':'Choose','options':['A','B','C']}

    def cleanup(self):
        self.c.shutdown()
        self.c.deleteLater()
        APP.processEvents()

    def worker(self,spec):
        results=[]
        th=threading.Thread(target=lambda:results.append(self.feed.request(spec,self.cancel)),daemon=True)
        th.start()
        until(lambda:bool(self.feed._tickets) or bool(results))
        return results

    def test_selection_rejects_bad_input_and_replay(self):
        output=self.worker(self.select)
        uid=self.feed.rows[0]['token']
        self.assertTrue(self.feed.respond(uid,{'options':['A','C']},False))
        self.assertTrue(self.feed.respond(uid,{'options':['unknown']},False))
        self.assertTrue(self.feed.respond(uid,{},False))
        self.assertFalse(output)
        self.assertFalse(self.feed.respond(uid,{'options':['A']},False))
        self.assertTrue(self.feed.respond(uid,{'options':['B']},False))
        until(lambda:bool(output))
        self.assertEqual(json.loads(output[0]['content'])['answer']['options'],['A'])
        self.assertEqual(self.feed.rows[0]['phase'],'submitted')
        self.assertFalse(self.c._history)

    def test_multiple_and_custom(self):
        spec=cp.normalize({**self.select,'multiple':True})
        self.assertEqual(cp.validate(spec,dict(options=['B','A'],custom='D')),{'options':['B','A'],'custom':'D'})
        self.assertRaises(ValueError,cp.validate,spec,{'options':['A','A']})
        self.assertRaises(ValueError,cp.validate,cp.normalize({**self.select,'allowCustom':False}),{'custom':'X'})

    def test_required_numeric_slider_checkbox_and_secret(self):
        spec=cp.normalize(dict(type='form',title='Task',fields=[
            dict(name='duration',type='slider',min=5,max=15,step=5),
            dict(name='goal',type='text',required=True),
            dict(name='check',type='checkbox',default=True),
            dict(name='priority',type='select',options=['a','b'],default='a'),
            dict(name='size',type='number',min=1,max=5)]))
        self.assertEqual(cp.validate(spec,{'goal':'Test','size':'2'}),{'duration':5,'goal':'Test','check':True,'priority':'a','size':2})
        for bad in [{},{'goal':'x','duration':6},{'goal':'x','size':'NaN'},{'goal':'x','size':6},{'goal':'x','check':'true'},
                    {'goal':'x','priority':'no'},{'goal':'SECRET_REF'}]:
            self.assertRaises(ValueError,cp.validate,spec,bad)
        for key in ['__proto__','constructor','password','token','secret']:
            self.assertRaises(ValueError,cp.normalize,dict(type='form',title='Test',fields=[dict(name=key,type='text')]))

    def test_display_only_and_persistence(self):
        for value in (25,60,90):
            self.assertTrue(self.worker(dict(type='progress',title='采集',percent=value))[0]['ok'])
        self.assertEqual(len(self.feed.rows),1)
        self.assertEqual(self.feed.rows[0]['percent'],90)
        self.worker(dict(type='todo',title='Plan',items=['a','b']))
        u=self.feed.rows[1]['token']
        self.feed.toggle(u,0)
        other=Cards(self.c)
        restored=other.feed(self.c.sessionId,'a'*32)
        self.assertEqual(restored.rows[1]['checked'],[0])
        self.assertEqual(restored.rows[1]['token'],u)
        self.assertNotIn('[REDACTED_SECRET]',self.feed.path.read_text('utf8'))

    def test_withdraw_cleans_only_its_card_and_checklist(self):
        self.worker(dict(type='todo',title='delete',items=['b']))
        keep=self.c.cards.feed(self.c.sessionId,'b'*32)
        keep._save()
        fenced=chr(96)*3+'todo\n{"title":"draft","items":["a"]}\n'+chr(96)*3
        key='a'*32+':'+cp.extract(fenced)['items'][0]['token']
        self.c.cards.check(self.c.sessionId,key,[0])
        self.c._history=[ChatMessage('user','keep',work_turn='b'*32),ChatMessage('assistant','ok'),
                         ChatMessage('user','remove',work_turn='a'*32),ChatMessage('assistant',fenced)]
        self.c._messages.reset(self.c._transcript_rows())
        self.c._persist()
        initial=self.feed.path
        self.assertTrue(initial.is_file())
        self.assertTrue(self.c.withdrawMessage(self.c.sessionId,2))
        self.assertEqual(self.c.cards.checklist(self.c.sessionId,key),[])
        self.assertTrue(keep.path.is_file())
        self.assertFalse(initial.exists())
        self.assertEqual(len(self.c._history),2)

    def test_handoff_does_not_repeat_cards(self):
        self.c._history=[ChatMessage('user','task',work_turn='a'*32),ChatMessage('assistant','report'),
                         ChatMessage('user','forward',work_turn='a'*32),ChatMessage('assistant','sent')]
        rows=self.c._transcript_rows()
        self.assertEqual(rows[1].get('cardTurn'),'a'*32)
        self.assertFalse(rows[3].get('cardTurn'))

    def test_waiting_label_and_tool_catalog(self):
        self.c._sessions.reset([{'sessionId':self.c.sessionId,'title':'x','subtitle':'生成中…'}])
        output=self.worker(self.select)
        self.assertEqual(self.c._sessions.rows[0]['subtitle'],'等待作答')
        self.feed.respond(self.feed.rows[0]['token'],{},True)
        until(lambda:bool(output))
        self.assertEqual(self.c._sessions.rows[0]['subtitle'],'生成中…')
        for name in ('','tutor','scientist'):
            self.c.templates.select(name)
            self.c.toolSettings._publish()
            items=[r for r in self.c.toolSettings.rows if r['id']==cp.NAME]
            self.assertEqual(len(items),1)
            self.assertTrue(items[0]['available'] and items[0]['enabled'])
            self.assertEqual(items[0]['category'],'对话卡片')

    def test_pending_loses_authority_on_reload_and_cancel(self):
        output=self.worker(self.select)
        key=self.feed.rows[0]['token']
        other=Cards(self.c)
        row=other.feed(self.c.sessionId,'a'*32)
        self.assertEqual(row.rows[0]['phase'],'expired')
        self.assertTrue(row.respond(key,{'options':['C']},False))
        self.cancel.set()
        until(lambda:bool(output) and self.feed.rows[0]['phase']=='expired')
        self.assertFalse(output[0]['ok'])
        self.assertTrue(self.feed.respond(key,{},True))

    def test_different_session_cannot_answer(self):
        output=self.worker(self.select)
        token=self.feed.rows[0]['token']
        prev=self.c.sessionId
        self.c.newSession()
        self.assertTrue(self.feed.respond(token,{},True))
        self.c._sid=prev
        self.assertFalse(self.feed.respond(token,{},True))
        until(lambda:bool(output))
        self.assertEqual(json.loads(output[0]['content'])['status'],'skipped')

    def test_fallback_fences_do_not_authorize(self):
        payload='说明\n'+chr(96)*3+'selection\n'+json.dumps(self.select)+'\n'+chr(96)*3
        decoded=cp.extract(payload)
        self.assertEqual(decoded['body'],'说明')
        self.assertEqual(decoded['items'][0]['phase'],'draft')
        payload=chr(96)*3+'approval\n{"title":"grant","id":"fake"}\n'+chr(96)*3
        d=cp.extract(payload)['items'][0]
        self.assertNotIn('id',d)
        self.assertNotIn('grant',str(d))
        self.assertRaises(ValueError,cp.normalize,dict(type='approval',title='unsafe'))
        self.assertRaises(ValueError,cp.normalize,dict(type='file',title='x',name='../a.txt',content='x'))
        self.assertEqual(cp.extract('ordinary')['items'],[])
        self.assertTrue(self.c.cards.compose(self.select,{'options':['invalid']}))
        self.c.draft='old'
        self.assertFalse(self.c.cards.compose(self.select,{'custom':'more'}))
        self.assertTrue(self.c.draft.startswith('old\n'))

    def test_tool_reserved_and_disable(self):
        for name in (cp.NAME,'show_card'):
            forged={'type':'function','function':{'name':name}}
            self.assertFalse(conversation.tool_schemas([forged],{}))
            self.assertFalse(conversation.tool_schemas([],{name:(forged,('service',name))}))
        self.c.templates.select('tutor')
        self.assertTrue(get_template('tutor').tool_allowed(cp.NAME))
        raw=get_template('tutor').to_raw()
        raw['policy']['deny'].append('show_card')
        self.assertFalse(AgentTemplate.from_raw(raw,builtin=True).tool_allowed(cp.NAME))
        self.c.toolSettings._publish()
        self.c.toolSettings.setTool(cp.NAME,False)
        self.assertFalse(self.c.toolSettings.snapshot()[1](cp.NAME))

    def test_diff_proposal_not_file_or_authority(self):
        q=dict(type='diff',name='x.txt',title='changes',before='old\n',after='new\n')
        output=self.worker(q)
        item=self.feed.rows[0]
        self.assertIn('+new',item['patch'])
        self.assertEqual(self.feed.respond(item['token'],{'accepted':False},False),'')
        until(lambda:bool(output))
        self.assertEqual(json.loads(output[0]['content'])['answer'],dict(accepted=False,grantsPermission=False,changedFiles=False))
        self.assertFalse((self.home/'x.txt').exists())

    def test_file_handling(self):
        target=self.home/'save.txt'
        self.assertTrue(self.c.cards.save(QUrl.fromLocalFile(str(target)),'file','demo.txt','hello'))
        self.assertEqual(target.read_text(),'hello')
        self.assertFalse(self.c.cards.save(QUrl.fromLocalFile(str(target)),'file','demo.js','bad'))
        self.assertFalse(self.c.cards.save(QUrl('https://example.org/file.txt'),'file','file.txt','x'))
        full=self.c.cards.preview('x.md','**ok**')
        self.assertEqual(Path(full.toLocalFile()).read_text(),'**ok**')
        self.assertFalse(self.c.cards.preview('../x.md','x').isValid())
        ref='a'*32+'/demo.docx'
        file=self.c.store.folder/'exports'/ref
        file.parent.mkdir(parents=True)
        file.write_bytes(b'DOCX mock')
        exported=self.home/'out.docx'
        self.assertTrue(self.c.cards.save(QUrl.fromLocalFile(str(exported)),'export',ref,''))
        self.assertEqual(exported.read_bytes(),file.read_bytes())

    def test_diff_preview_revision_guard_and_boundary(self):
        target=self.home/'a.txt'
        target.write_text('a\nb\n',encoding='utf8')
        args={'path':'a.txt','old':'a','new':'A'}
        s,old=card_review.preview(self.home,'edit_file',args)
        self.assertIn('-a',s);self.assertIn('+A',s)
        self.assertIn('+xyz',card_review.preview(self.home,'edit_file',dict(path='a.txt',new='xyz',end_line=1))[0])
        self.assertTrue(old)
        def prompt(title,payload,cancel,preview=None):
            self.assertTrue(preview)
            target.write_text('other\n')
            return True
        self.assertRaises(PermissionError,card_review.ask,prompt,self.home,'edit_file',args,self.cancel)
        self.assertFalse(card_review.preview(self.home,'edit_file',dict(args,path='../tmp.txt'))[0])
        self.assertFalse(card_review.preview(self.home,'shell_exec',dict(command='echo safe'))[0])

    def test_real_change_card_persists_acceptance(self):
        review=self.c.changeReview
        review.begin()
        key=review.active
        review.entries[key]=dict(ids=[],files=[dict(name='x.txt')],restored=False)
        self.c._messages.append({'roleName':'assistant','changeKey':key})
        review.accept(key)
        self.assertTrue(review.card(key)['accepted'])
        self.assertTrue(review.saved()[key]['accepted'])

    def test_tool_batch_cannot_combine_decision_with_action(self):
        class Client:
            def list_tools(self,**kw):return [{'type':'function','function':{'name':'keystone_write_file','parameters':{'type':'object'}}}]
            def stream_chat(inner,messages,tools,**kw):
                if messages[-1].role=='tool':
                    self.assertTrue(all(not json.loads(r.content)['ok'] for r in messages[-2:]))
                    return CompletionResult('ok')
                calls=[{'type':'function','id':str(i),'function':{'name':name,'arguments':json.dumps(args)}} for i,(name,args) in enumerate(
                        [('show_card',self.select),('keystone_write_file',{'path':'x','content':'no'})])]
                return CompletionResult('',tool_calls=calls)
        result=conversation.run(Client(),[ChatMessage('user','card')],model='local',effort=None,cancel=self.cancel,
              authorize=lambda *_:self.fail('action executed'),on_card=lambda *_:self.fail('card action'),chunk=lambda _:None,
              checkpoint=lambda _:None,status=lambda _:None,next_round=lambda:None)
        self.assertEqual(result.text,'ok')

    def test_status_and_model(self):
        self.c._models=['a','b']
        self.c.setModel('b')
        self.assertEqual(self.c.model,'b')
        self.c.setCardTemperature(1.25)
        self.assertEqual(self.c.temperature,1.25)
        self.c.setCardTemperature(-1)
        self.assertEqual(self.c.temperature,1.25)
        self.c._busy=True
        self.c.setCardTemperature(.3)
        self.c._busy=False
        self.assertEqual(self.c.temperature,1.25)
        t=ChatMessage('user','text',work_turn='a'*32,todos=[{'text':'x','status':'pending'}])
        self.c._history=[t,ChatMessage('assistant','out')]
        self.c._messages.reset(self.c._transcript_rows())
        self.assertEqual(self.c._messages.rows[-1]['cardTurn'],t.work_turn)
        self.c.toggleTodo(t.work_turn,0)
        self.assertEqual(t.todos[0]['status'],'completed')
        self.assertEqual(self.c.store.load_session(self.c.sessionId)['messages'][0]['todos'][0]['status'],'completed')

    def test_team_real_scheduler_holds_lane_stops_only_one(self):
        agents=[team.SubAgent('a','Alpha','','A'),team.SubAgent('b','Beta','','B'),team.SubAgent('c','Gamma','','C')]
        barrier=threading.Event()
        result=[]
        started=[]
        def vendor(*args,**kw):
            token=kw['cancel_event']
            started.append(token)
            barrier.wait(5)
            return 'answer '+token.role
        def job():
            result.extend(team.run_sub_agents(agents,{},default_provider={'model':'test'},default_model='test',cancel_event=self.cancel))
        with patch.object(team,'provider_chat',side_effect=vendor):
            th=threading.Thread(target=job,daemon=True);th.start()
            until(lambda:len(started)==3 and len(self.feed.team)==3)
            self.feed.control(self.feed.team[0]['uid'],'pause')
            self.feed.control(self.feed.team[1]['uid'],'stop')
            barrier.set()
            until(lambda:self.feed.team[2]['phase']=='done')
            self.assertTrue(th.is_alive())
            self.assertEqual(self.feed.team[0]['phase'],'paused')
            self.assertFalse(self.cancel.is_set())
            self.feed.control(self.feed.team[0]['uid'],'resume')
            until(lambda:not th.is_alive())
            self.assertEqual([r.ok for r in result],[True,False,True])
            self.assertFalse(result[1].output)

    def test_pause_read_and_parent_cancel(self):
        lane=self.cancel.lanes([team.SubAgent('a','A','','')])[0]
        reader=card_agents.PauseAwareReader(io.BytesIO(b'hello'),lane)
        lane.change('pause')
        values=[]
        th=threading.Thread(target=lambda:values.append(reader.read()),daemon=True)
        th.start();time.sleep(.07)
        self.assertFalse(values)
        lane.change('resume')
        th.join(1)
        self.assertEqual(values,[b'hello'])
        self.cancel.set()
        self.assertRaises(OSError,reader.read)

    def test_shutdown_during_gateway_probe_and_card(self):
        start=threading.Event()
        resume=threading.Event()
        calls=[]
        thread=[]
        class Client:
            def health(inner):
                thread.append(threading.current_thread())
                start.set()
                resume.wait(4)
                return True,'ok'
            def list_models(inner,**kw):
                calls.append('models')
                return []
        self.c.factory=lambda _:Client()
        self.c._events.message.connect(lambda msg,_data:calls.append(msg))
        self.c.refreshConnection()
        self.assertTrue(start.wait(2))
        result=self.worker(self.select)
        self.c.shutdown()
        resume.set()
        thread[0].join(2)
        until(lambda:bool(result))
        APP.processEvents()
        self.assertFalse(result[0]['ok'])
        self.assertEqual(calls,[])

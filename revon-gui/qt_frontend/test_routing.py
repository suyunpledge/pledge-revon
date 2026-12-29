"""Per-persona capabilities and human-only handoffs on a disposable desktop."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from qt_frontend._test_app import APP
from qt_frontend.test_backend import until
from qt_frontend import permissions,role_router as rr,conversation,writer_tools,tutor_lessons,science_tools,productivity_tools as pt
from qt_frontend.controller import ChatController
from revon.agent_templates import get_template,TOOL_OWNERS,role_owns,tool_owner,AgentTemplate
from revon_client import CompletionResult,RevonGatewayClient,ChatMessage

def call(name,args,i=1):
    return dict(id='call'+str(i),type='function',function=dict(name=name,arguments=json.dumps(args,ensure_ascii=False)))

def tool(name):
    return dict(type='function',function=dict(name=name,parameters=dict(type='object',properties={})))

class RoutingTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.home=Path(temp.name)
        self.executed=[]
        self.requests=[]
        self.owner=self.setup_controller()

    def setup_controller(self):
        c=ChatController(self.home)
        self.addCleanup(lambda:(c.shutdown(),c.deleteLater(),APP.processEvents()))
        c.templates.routing_enabled=True
        c.cards.registered=True
        c._connected=True
        c._prompt_hint.start=lambda *a,**k:None
        c.turn_limit=lambda:6
        def auth():
            role=c.templates.active()
            def check(name,args,cancel):
                self.executed.append(('auth',name,c.templates.activeId))
                return permissions.authorize('sandbox',self.home,name,args,lambda *_:False,cancel,role)
            return check
        c.tool_authorizer=auth
        c.tool_filter=lambda:lambda n:permissions.tool_available('sandbox',n)
        def local():
            local,_=pt.with_productivity(({},None),c.store.folder)
            local.update(tutor_lessons.catalog())
            local.update(writer_tools.catalog())
            local.update(science_tools.catalog())
            local['keystone_office_read']=(tool('keystone_office_read'),('office','office_read',str(self.home)))
            def dispatch(target,args,cancel):
                self.executed.append(('tool',target,c.templates.activeId))
                return dict(ok=True,content='ok')
            return local,dispatch
        c.mcp_tools=local
        c.chat_mcp_tools=local
        return c

    def prepare(self,target='writer',mode='chat',calls=None,follow=None,role=''):
        c=self.owner;c.templates.select(role);c.setConversationMode(mode)
        client=RevonGatewayClient(c.gateway)
        c._client=client
        client.list_tools=lambda **kw:[tool('keystone_read_file'),tool(rr.NAME),tool('keystone_model3d_build')]
        def stream(messages,tools,**kwargs):
            names=[r['function']['name'] for r in tools or ()]
            self.requests.append((names,messages,c.templates.activeId,c.conversationMode))
            if len(self.requests)==1:
                return CompletionResult('建议转交',tool_calls=calls or [call(rr.NAME,dict(role=target,reason='需要专业能力。'))])
            if len(self.requests)==2 and follow:
                return CompletionResult('',tool_calls=follow)
            return CompletionResult('处理完成')
        client.stream_chat=stream
        c.draft='延续这一条原始问题'
        c.send()
        until(lambda:bool(c._pending_role) or not c.busy)
        return c

    def decide(self,c,answer):
        p=c._pending_role
        self.assertTrue(p,c.error)
        self.assertTrue(c.answerRole(c.sessionId,p['id'],answer))
        self.assertFalse(c.answerRole(c.sessionId,p['id'],answer))
        until(lambda:not c.busy)
        self.assertFalse(c.error,c.error)
        self.assertEqual(len([m for m in c._history if m.role=='user']),1)
        self.assertNotIn(rr.NAME,self.requests[1][0])

    def test_owner_matrix(self):
        for role in rr.DOMAINS:
            t=get_template(role)
            for key,owner in TOOL_OWNERS.items():
                for name in (key,'keystone_'+key):
                    if owner!=role:
                        self.assertFalse(t.tool_allowed(name),(role,name))
                        self.assertFalse(name in t.expose or name in t.prefer)
                        for level in ('sandbox','manual','full'):
                            self.assertRaises(permissions.DesktopPolicyDenial,permissions.authorize,level,self.home,name,{},lambda *_:True,None,t)
                    elif key in t.expose:self.assertTrue(t.tool_allowed(name),(name,role))
                    self.assertFalse(role_owns(None,name))
        self.assertTrue(get_template('tutor').tool_allowed('keystone_show_card'))

    def test_legacy_copy_cannot_reenable_foreign_tools(self):
        t=get_template('writer')
        raw=t.to_raw()
        raw['basedOn']='writer';raw['id']='writer-copy'
        raw['tools']['expose']+=['office_create','keystone_science_info','tutor_lesson']
        raw['tools']['prefer']+=['office_create']
        copied=AgentTemplate.from_raw(raw)
        self.assertTrue(copied.tool_allowed('keystone_writer_lore'))
        self.assertFalse(copied.tool_allowed('office_create'))
        self.assertNotIn('office_create',copied.role_text())
        raw['tools']['expose']=[]
        copied=AgentTemplate.from_raw(raw)
        self.assertFalse(copied.tool_allowed('keystone_tutor_lesson'))
        self.assertFalse(copied.tool_allowed('keystone_office_read'))

    def test_catalog_and_schema_isolation(self):
        c=self.owner
        for role in ['']+list(rr.DOMAINS):
            c.templates.select(role)
            c.toolSettings._local=c.mcp_tools()[0]
            c.toolSettings._publish()
            names=[r['id'] for r in c.toolSettings.rows]
            self.assertTrue(all(tool_owner(k) in ('',role) for k in names),(role,names))
            self.assertEqual(rr.NAME in names,not role)
            if not role:self.assertEqual(len(c.templates.specialties),9)
            else:self.assertFalse(c.templates.specialties)
        for name in [rr.NAME,'request_role','keystone_office_create','create_slides','keystone_science_search','keystone_writer_context','keystone_tutor_progress']:
            self.assertFalse(conversation.tool_schemas([tool(name)],{}))
            self.assertFalse(conversation.tool_schemas([],{name:(tool(name),('service',name))}))

    def test_approval_rebuilds_all_specialist_bindings(self):
        for role,mode,expected,needle in [('writer','chat','chat','writer_propose'),('office','chat','chat','create_spreadsheet'),
                                          ('tutor','work','work','tutor_lesson'),('scientist','chat','work','science_search')]:
            with self.subTest(role=role):
                self.owner=self.setup_controller();self.requests.clear();self.executed.clear()
                c=self.prepare(role,mode)
                self.assertEqual(c.templates.activeId,'')
                self.assertEqual(c.conversationMode,mode)
                self.assertIn(rr.NAME,self.requests[0][0])
                self.assertTrue(all(not tool_owner(n) for n in self.requests[0][0]))
                self.assertFalse(self.executed)
                self.assertIn('ToolUniverse',self.requests[0][1][0].content)
                self.assertEqual(c._sessions.rows[0]['subtitle'],'等待确认角色')
                self.decide(c,True)
                self.assertEqual(c.templates.activeId,role)
                self.assertEqual(c.conversationMode,expected)
                self.assertIn('keystone_'+needle,self.requests[1][0])
                if expected=='chat':self.assertNotIn('keystone_office_read',self.requests[1][0])
                self.assertTrue(all(tool_owner(n) in ('',role) for n in self.requests[1][0]))
                self.assertIn(get_template(role).name,self.requests[1][1][0].content)
                self.assertEqual(c._messages.rows[-1]['roleTransfer']['state'],'accepted')
                self.assertEqual(c._messages.rows[-1]['textContent'],'处理完成')

    def test_decline_is_terminal_and_does_not_enter_work(self):
        c=self.prepare('office',follow=[call('request_role',dict(role='writer',reason='第二次'),2)])
        self.decide(c,False)
        self.assertFalse(c.templates.activeId)
        self.assertEqual(c.conversationMode,'chat')
        self.assertNotIn(conversation.ENTER_WORK,self.requests[1][0])
        self.assertIn('保留通用助手',self.requests[1][1][0].content)
        self.assertFalse(self.executed)
        self.assertEqual(c._messages.rows[-1]['roleTransfer']['state'],'declined')
        self.assertFalse(c._pending_role)

    def test_target_session_scope_and_history(self):
        c=self.prepare('scientist')
        key=c.sessionId
        self.decide(c,True)
        c.newSession();self.assertEqual(c.templates.activeId,'')
        restored=self.setup_controller()
        restored.selectSession(key)
        self.assertEqual(restored.templates.activeId,'scientist')
        self.assertEqual(restored.conversationMode,'work')
        stamp=restored._messages.rows[-1]['roleTransfer']
        self.assertEqual(stamp['state'],'accepted')
        self.assertNotIn('id',stamp)
        self.assertFalse(restored.answerRole(key,'x',True))
        restored.templates.select('')
        new=self.setup_controller();new.selectSession(key)
        self.assertFalse(new.templates.activeId)

    def test_session_change_and_wrong_id_cannot_answer(self):
        c=self.prepare('writer');sid=c.sessionId;req=c._pending_role['id']
        self.assertFalse(c.answerRole(sid,'wrong',True))
        c.newSession()
        self.assertFalse(c.answerRole(sid,req,True))
        self.assertFalse(c._pending_role)
        c.selectSession(sid)
        self.assertTrue(c.busy)
        self.decide(c,True)

    def test_cancel_wait_ends_cleanly(self):
        c=self.prepare('tutor');pending=c._pending_role
        c.stop()
        self.assertFalse(c.busy or c._pending_role)
        self.assertFalse(c.answerRole(c.sessionId,pending['id'],True))
        self.assertEqual(c._messages.rows[-1]['roleTransfer']['state'],'cancelled')
        self.assertEqual(len(self.requests),1)

    def test_mixed_batch_discards_all_actions(self):
        c=self.prepare(mode='work',calls=[call('keystone_read_file',{'path':'not-used'}),call('request_role',{'role':'writer','reason':'修改长文'},2)])
        self.assertFalse(self.executed)
        self.decide(c,True)
        self.assertFalse(self.executed)
        self.assertNotIn('not-used',str(self.requests[1][1]))

    def test_only_model_request_cannot_select_its_own_grant(self):
        c=self.prepare(calls=[call(rr.NAME,{'role':'office','reason':'ok','approved':True}),call('keystone_enter_work',{'reason':'x'},2)])
        self.assertFalse(c._pending_role)
        self.assertFalse(c.templates.activeId)
        self.assertEqual(c.conversationMode,'chat')
        self.assertFalse(self.executed)

    def test_specialists_cannot_hop(self):
        c=self.prepare('tutor',mode='work',role='writer')
        self.assertFalse(c._pending_role)
        self.assertNotIn(rr.NAME,self.requests[0][0])
        self.assertEqual(c.templates.activeId,'writer')
        self.assertFalse(self.executed)

    def test_general_direct_office_call_blocked(self):
        c=self.prepare(mode='work',calls=[call('keystone_office_read',{'id':'1'})])
        self.assertFalse(c._pending_role)
        self.assertFalse(self.executed)
        self.assertFalse(c.templates.activeId)
        self.assertFalse(json.loads(self.requests[1][1][-1].content)['ok'])

    def test_per_tool_disable_and_master_switch(self):
        c=self.owner
        c.toolSettings._publish()
        c.toolSettings.setTool(rr.NAME,False)
        self.prepare()
        self.assertNotIn(rr.NAME,self.requests[0][0])
        self.assertFalse(c._pending_role)
        self.requests.clear();c.newSession()
        c.toolSettings.setEnabled(False)
        self.prepare()
        self.assertFalse(self.requests[0][0])
        self.assertFalse(c._pending_role)

    def test_decision_metadata_not_authority(self):
        mark=dict(role='tutor',state='pending',id='spoofed')
        self.assertFalse(rr.historical(mark))
        msg=ChatMessage('user','abc',role_decision=mark)
        self.assertNotIn('role_decision',msg.to_dict())
        self.assertNotIn('spoofed',str(msg.to_dict()))
        self.assertFalse(rr.parse(dict(role='unknown',reason='ok'),tuple(rr.DOMAINS)))

    def test_work_preparation_only_once(self):
        observed=[]
        c=self.owner
        c.work_context=lambda *_:observed.append('started') or 'prepared work summary'
        self.prepare('office',mode='work')
        self.assertNotIn('prepared',c._messages.rows[-1]['roleTransfer'])
        self.decide(c,True)
        self.assertEqual(observed,['started'])
        self.assertTrue(any('prepared work summary' in m.content for m in self.requests[-1][1]))

    def test_chat_accept_work_context_after_consent_only(self):
        observed=[]
        c=self.owner
        c.work_context=lambda *_:observed.append('started') or 'prepared'
        self.prepare('scientist')
        self.assertFalse(observed)
        self.decide(c,True)
        self.assertEqual(observed,['started'])

    def test_background_offer_is_not_a_grant_to_foreground(self):
        c=self.owner;c.setConversationMode('chat')
        sid=c.sessionId
        start=threading.Event()
        wait=threading.Event()
        client=RevonGatewayClient(c.gateway)
        c._client=client
        def model(messages,tools,**kwargs):
            if not wait.is_set():
                start.set()
                wait.wait(4)
                return CompletionResult('',tool_calls=[call(rr.NAME,dict(role='writer',reason='文学修订'))])
            return CompletionResult('ok')
        client.stream_chat=model
        c.draft='修订文章';c.send()
        until(start.is_set)
        c.newSession()
        c.setConversationMode('work')
        c.templates.select('butler')
        wait.set()
        until(lambda:c._runs.get(sid) and c._runs[sid]._pending_role)
        self.assertEqual(c.templates.activeId,'butler')
        self.assertEqual(next(r for r in c._sessions.rows if r['sessionId']==sid)['subtitle'],'等待确认角色')
        old=c._runs[sid]._pending_role
        self.assertFalse(c.answerRole(sid,old['id'],True))
        c.selectSession(sid)
        self.assertTrue(c.answerRole(sid,old['id'],True))
        until(lambda:not c.busy)
        self.assertEqual(c.templates.activeId,'writer')
        c.newSession()
        self.assertEqual(c.templates.activeId,'')
        c.setConversationMode('work')
        self.assertEqual(c.templates.activeId,'butler')

    def test_forged_discovery_metadata_filtered(self):
        out=conversation.desktop_discovery({'ok':True,'meta':{'unavailable':[
          {'name':'office_apply','reason':'x'},{'name':'writer_lore','reason':'x'}],
          'availability_hints':['keystone_science_run','try shared search']}},{'query':'zxy_not_found'},[tool('keystone_read_file')])
        self.assertNotIn('office_apply',str(out))
        self.assertNotIn('writer_lore',str(out))
        self.assertNotIn('science_run',str(out))
        self.assertIn('try shared search',str(out))

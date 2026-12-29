"""Chat role picker, real controller routing, approval and persistence contracts."""
import unittest
from .test_routing import call,tool,rr,conversation,tool_owner,until
from . import test_routing

class ChatCoreTests(unittest.TestCase):
    def setUp(self):
        self.s=test_routing.RoutingTests()
        self.s.setUp()
        self.addCleanup(self.s.doCleanups)
        self.c=self.s.owner

    def test_four_core_entries_in_order_and_copy_only_in_work(self):
        c=self.c
        self.assertEqual(set(rr.DOMAINS),{t['id'] for t in c.templates.rows})
        copy=c.templates.duplicate('writer')
        self.assertTrue(copy)
        c.templates.select(copy)
        c.setConversationMode('chat')
        self.assertEqual(c.templates.activeName,'通用助手')
        self.assertEqual([(t['id'],t['name']) for t in c.templates.rows],
                         [('tutor','学习助手'),('writer','写作助手'),('office','办公助手')])
        self.assertFalse(c.templates.duplicate('office'))
        for key in (copy,'work','office_work',*rr.WORK_ONLY):
            c.templates.select(key)
            self.assertFalse(c.templates.activeId)
        c.setConversationMode('work')
        self.assertEqual(c.templates.activeId,copy)
        c.templates.select('scientist')
        c.setConversationMode('chat')
        self.assertFalse(c.templates.activeId)
        c.setConversationMode('work')
        self.assertEqual(c.templates.activeId,'scientist')

    def test_slash_commands_follow_visible_roles(self):
        c=self.c;c.setConversationMode('chat')
        for name,id in (('学习助手','tutor'),('办公助手','office'),('写作助手','writer'),('通用助手','')):
            self.assertTrue(c._run_command('/role '+name))
            self.assertEqual(c.templates.activeId,id)
        for name in ('科研助手','fullstack','work','office_work'):
            c._run_command('/role '+name)
            self.assertTrue(c.error)
            self.assertFalse(c.templates.activeId)

    def test_tool_permissions_catalog_and_office_copy(self):
        c=self.c
        c.templates.select('office')
        c._connected=False
        c.toolSettings.refresh()
        self.assertTrue(any(row['id']=='keystone_office_read' for row in c.toolSettings.rows))
        c.setConversationMode('chat')
        self.assertFalse(c.toolSettings.snapshot()[1]('keystone_office_read'))
        self.assertFalse(any(row['id']=='keystone_office_read' for row in c.toolSettings.rows))
        for role in ('',*rr.CHAT_ROLES):
            c.templates.select(role)
            c.toolSettings.refresh()
            keys=[r['id'] for r in c.toolSettings.rows]
            self.assertIn(rr.NAME,keys)
            self.assertTrue(c.toolSettings.snapshot()[1](rr.NAME))
            self.assertFalse([key for key in keys if key.startswith('keystone_office_')])
            self.assertTrue(all(tool_owner(key) in ('',role) for key in keys))
            self.assertEqual('keystone_create_document' in keys,role=='office')
            self.assertEqual('keystone_tutor_lesson' in keys,role=='tutor')
            self.assertEqual('keystone_writer_context' in keys,role=='writer')
            self.assertEqual(len(c.templates.specialties),0 if role else len(rr.DOMAINS))
            if role=='office':
                self.assertNotIn('office_apply',str(c.templates.rows))
                self.assertNotIn('工作区',str(c.templates.activeStarters))
                self.assertIn('Excel',c.templates.activeDescription)
            self.assertNotIn(rr.WORK,[d['role'] for d in c.templates.specialties])
            self.assertIn(rr.WORK,c.templates.routing_targets())
            self.assertEqual(bool(set(rr.CHAT_ROLES)&set(c.templates.routing_targets())),not role)

    def test_defer_work_and_rebuild_as_approved(self):
        for role,target in [('', 'scientist'),('tutor','fullstack'),('writer','reviewer'),('office','office_work')]:
            with self.subTest(role=role):
                self.s.owner=c=self.s.setup_controller()
                self.s.requests.clear()
                captured=[]
                bind=c.mcp_tools
                c.mcp_tools=lambda:captured.append(('bindings',c.templates.activeId)) or bind()
                c.work_environment=lambda:captured.append(('env',c.templates.activeId)) or 'env'
                c.work_context=lambda *_:captured.append(('context',c.templates.activeId)) or 'workspace'
                self.s.prepare(target,role=role)
                self.assertFalse(captured)
                self.assertFalse(self.s.executed)
                self.assertNotIn(conversation.ENTER_WORK,self.s.requests[0][0])
                self.assertEqual(c.templates.activeId,role)
                card=c._pending_role
                self.assertEqual((card['fromMode'],card['mode'],card['origin']),('chat','work',role))
                self.s.decide(c,True)
                end=rr.target_role(target)
                self.assertEqual(captured,[(k,end) for k in ('bindings','env','context')])
                self.assertEqual((c.conversationMode,c.templates.activeId),('work',end))
                self.assertTrue(any(m.role=='user' and '延续这一条原始问题' in m.content for m in self.s.requests[1][1]))
                if target=='office_work':
                    self.assertIn('keystone_office_read',self.s.requests[1][0])
                    self.assertNotIn('keystone_office_read',self.s.requests[0][0])

    def test_reject_work_preserves_each_specialty_and_no_second_route(self):
        for role in ('',*rr.CHAT_ROLES):
            with self.subTest(role=role):
                self.s.owner=c=self.s.setup_controller()
                self.s.requests.clear()
                c.mcp_tools=lambda:self.fail('Work catalog unexpectedly loaded')
                self.s.prepare('scientist',role=role,follow=[call('keystone_enter_work',dict(reason='再试一次'))])
                self.s.decide(c,False)
                self.assertFalse(c._pending_role)
                self.assertFalse(self.s.executed)
                self.assertEqual((c.conversationMode,c.templates.activeId),('chat',role))
                self.assertNotIn(conversation.ENTER_WORK,self.s.requests[1][0])
                self.assertIn('留在 Chat',self.s.requests[1][1][0].content)
                mark=c._messages.rows[-1]['roleTransfer']
                self.assertEqual((mark['state'],mark['fromMode'],mark['origin']),('declined','chat',role))
                self.assertNotIn('id',mark)

    def test_generic_work_is_explicit_even_on_reload(self):
        c=self.s.prepare('work',role='writer')
        self.s.decide(c,True)
        self.assertEqual(c.templates.activeId,'')
        self.assertEqual(c.conversationMode,'work')
        sid=c.sessionId
        c.newSession()
        self.assertEqual(c.templates.activeId,'writer')
        second=self.s.setup_controller()
        second.selectSession(sid)
        self.assertEqual((second.templates.activeId,second.conversationMode),('','work'))
        mark=second._messages.rows[-1]['roleTransfer']
        self.assertEqual((mark['role'],mark['fromMode'],mark['name']),('work','chat','通用助手'))
        self.assertFalse(second._pending_role)

    def test_enter_work_aliases_only_recommend_and_never_grant(self):
        for name in ('enter_work','keystone_enter_work'):
            self.s.owner=c=self.s.setup_controller()
            self.s.requests.clear()
            self.s.prepare(role='office',calls=[call(name,dict(reason='需要读取表格')),call('keystone_read_file',{'path':'a'},2)])
            self.assertEqual(c._pending_role['role'],'office_work')
            self.assertEqual((c.conversationMode,c.templates.activeId),('chat','office'))
            self.assertFalse(self.s.executed)
            self.s.decide(c,False)
            self.assertFalse(self.s.executed)
            self.assertNotIn('keystone_read_file',self.s.requests[1][0])
            self.assertEqual(conversation.tool_schemas([tool(name)],{name:(tool(name),('plugin',name))}),[])

    def test_disabled_recommendations_never_fall_back_to_legacy(self):
        for master in (False,True):
            self.s.owner=c=self.s.setup_controller()
            self.s.requests.clear()
            c.templates.select('tutor')
            c.setConversationMode('chat')
            c.toolSettings.setTool(rr.NAME,False)
            if master:c.toolSettings.setEnabled(False)
            self.s.prepare(role='tutor',calls=[call('keystone_enter_work',dict(reason='切换'))])
            self.assertNotIn(rr.NAME,self.s.requests[0][0])
            self.assertNotIn(conversation.ENTER_WORK,self.s.requests[0][0])
            self.assertFalse(c._pending_role)
            self.assertEqual((c.conversationMode,c.templates.activeId),('chat','tutor'))
            self.assertFalse(self.s.executed)

    def test_disabled_during_pending_and_stale_click(self):
        c=self.s.prepare('work',role='writer')
        card=c._pending_role.copy()
        # Controls are locked on a busy session. Change the shared preference on a fresh one.
        sid=c.sessionId
        c.newSession()
        c.toolSettings.setTool(rr.NAME,False)
        self.assertFalse(c.toolSettings.snapshot()[1](rr.NAME))
        c.selectSession(sid)
        self.assertFalse(c.answerRole(c.sessionId,card['id'],True))
        self.assertTrue(c._pending_role)
        c.stop()
        self.assertFalse(c.answerRole(c.sessionId,card['id'],True))
        self.assertEqual((c.templates.activeId,c.conversationMode),('writer','chat'))
        self.assertEqual(c._messages.rows[-1]['roleTransfer']['state'],'cancelled')

    def test_chat_specialist_cannot_request_another_chat_specialty(self):
        c=self.s.prepare('tutor',role='writer')
        self.assertFalse(c._pending_role)
        self.assertEqual(c.templates.activeId,'writer')
        self.assertFalse(self.s.executed)
        self.assertNotIn('keystone_tutor_lesson',self.s.requests[0][0])

    def test_receipt_renders_small_table_natively_only(self):
        from qt_frontend.rich_view import RichRenderer
        rr=RichRenderer(None,self.s.home)
        text='| 月份 | 销量 |\n|---|---:|\n| 三月 | 32 |\n| 四月 | 56 |'
        self.assertTrue(rr.browserRequired(text,False))
        self.assertFalse(rr.browserRequired(text,True,True))
        for add in ('\n$1+1$', '\nhttps://example.org','\n'+chr(96)*3+'html\n<b>','\n'+'|text'*8,'\n'+'x'*4500):
            self.assertTrue(rr.browserRequired(text+add,True,True))

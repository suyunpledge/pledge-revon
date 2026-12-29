"""Writer module contracts with temporary manuscripts and synthetic data only."""
import json, tempfile, threading, unittest
from pathlib import Path
from PySide6.QtCore import QUrl
from qt_frontend._test_app import APP
from qt_frontend import writer_tools as wt,writer_text as prose,conversation
from qt_frontend.writer_book import Book,fields,preview
from qt_frontend.controller import ChatController
from qt_frontend.permissions import authorize,DesktopPolicyDenial
from revon.agent_templates import get_template,WRITER_TOOLS,writer_role
from revon_client import ChatMessage

class WriterTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name)
        self.book=Book(self.home,'story')
        self.stop=threading.Event()
        self.notice=[]
        self.turn=wt.WriterTurn(self.book,None,lambda *x:self.notice.append(x))

    def owner(self):
        c=ChatController(self.home)
        def clean():
            c.shutdown();c.deleteLater();APP.processEvents()
        self.addCleanup(clean)
        c._prompt_hint.start=lambda *a,**kw:None
        c.templates.select('writer')
        return c

    def seed(self,text='序章\n\n雨后灯灭。',**more):
        d=self.book.read()
        return self.book.save(d['rev'],{**fields(d),'body':text,**more})

    def run_tool(self,fn,args):
        r=self.turn.call(fn,args,self.stop)
        self.assertTrue(r['ok'],r)
        return json.loads(r['content'])

    def test_only_writer_and_copies(self):
        c=self.owner()
        for mode in ['chat','work']:
            c.setConversationMode(mode)
            for name in (('writer',c.templates.duplicate('writer')) if mode=='work' else ('writer',)):
                c.templates.select(name);self.assertTrue(c.writer.enabled)
                rows={r['id'] for r in c.toolSettings.rows if r['category']=='写作助手' and r['available']}
                self.assertEqual(rows,wt.TOOLS)
                self.assertEqual(set(wt.bind(({},None),c)[0]),wt.TOOLS)
            for name in ('','tutor','researcher','office'):
                c.templates.select(name);self.assertFalse(c.writer.enabled)
                self.assertFalse(wt.bind(({},None),c)[0])
                self.assertFalse(c.toolSettings.snapshot()[1](wt.CONTEXT))
                self.assertFalse(any(r['category']=='写作助手' for r in c.toolSettings.rows))

    def test_sandbox_and_role_policy(self):
        self.assertEqual(WRITER_TOOLS,set(wt.LABELS))
        for name in wt.TOOLS:
            for profile in ('sandbox','manual','full'):
                with self.assertRaises(DesktopPolicyDenial):
                    authorize(profile,self.home,name,{},lambda *_:True,self.stop)
            grant=authorize('sandbox',self.home,name,{},lambda *_:False,self.stop,get_template('writer'))
            self.assertTrue(grant)
        self.assertFalse(get_template('writer').tool_allowed('shell_exec'))
        self.assertFalse(get_template('writer').tool_allowed('delete_file'))

    def test_reserved_tool_names(self):
        for alias in list(wt.TOOLS)+list(WRITER_TOOLS):
            fake={'type':'function','function':{'name':alias}}
            self.assertFalse(conversation.tool_schemas([fake],{}))
            self.assertFalse(conversation.tool_schemas([],{alias:(fake,('service',alias))}))
        self.assertEqual({r['function']['name'] for r in conversation.tool_schemas([],wt.catalog())},wt.TOOLS)
        self.assertIn('keystone_writer_lore',wt.TOOLS)

    def test_tools_disabled(self):
        c=self.owner()
        c.toolSettings.setTool(wt.PROPOSE,False)
        self.assertFalse(c.toolSettings.snapshot()[1](wt.PROPOSE))
        self.assertTrue(c.toolSettings.snapshot()[1](wt.CONTEXT))
        c.toolSettings.setEnabled(False)
        self.assertFalse(c.toolSettings.snapshot()[0])

    def test_no_mutation_until_accept_and_no_replay(self):
        res=self.run_tool(wt.PROPOSE,dict(mode='replace',title='题目',text='正文'))
        self.assertEqual(res['state'],'pending')
        self.assertEqual(self.book.read()['body'],'')
        self.assertEqual(len(self.notice),1)
        ident=self.notice[0][1]
        self.assertRaises(ValueError,self.book.decide,'fake',True)
        self.assertFalse(self.turn.call(wt.PROPOSE,dict(mode='replace',text='覆盖'),self.stop)['ok'])
        self.assertEqual(self.book.decide(ident,True)['body'],'正文')
        self.assertRaises(ValueError,self.book.decide,ident,True)

    def test_selected_utf16(self):
        head='🌦️ 第一章\n'
        middle='售票处有灯。'
        tail='\n后文未选中'
        d=self.seed(head+middle+tail)
        start=prose.utf16(head)
        span=prose.offsets(d['body'],start,start+len(middle))
        self.turn.focus={'action':'replace','span':span,'selection':True,'rev':d['rev']}
        data=self.run_tool(wt.CONTEXT,dict(part='tail'))
        self.assertEqual(data['excerpt'],middle)
        self.assertNotIn(tail,str(data))
        self.assertFalse(self.turn.call(wt.PROPOSE,{'mode':'append','text':'a'},self.stop)['ok'])
        self.run_tool(wt.PROPOSE,dict(mode='replace',text='站灯亮着。'))
        d=self.book.decide(self.notice[-1][1],True)
        self.assertEqual(d['body'],head+'站灯亮着。'+tail)
        self.assertRaises(ValueError,prose.offsets,'🌦',0,1)

    def test_context_bounded_and_anchored(self):
        body='第一章 期限\n'+'甲'*8000+'\n第二章 寄信\n车票放在桌上。'
        self.seed(body,notes='[ ] 车票上的印章\n[x] 已付的房租\n人物｜林玉｜护士')
        data=self.run_tool(wt.CONTEXT,{})
        self.assertEqual(data['next'],6000)
        self.assertTrue(len(data['excerpt'])<=6000)
        self.assertEqual(data['openThreads'],1)
        self.assertIn('车票上的印章',data['notes'])
        self.assertNotIn('已付的房租',data['notes'])
        self.assertFalse(self.turn.call(wt.PROPOSE,dict(mode='replace',text='x'),self.stop)['ok'])
        hit=self.run_tool(wt.CONTEXT,dict(part='search',query='车票'))
        self.assertTrue(hit['found'])
        self.run_tool(wt.PROPOSE,dict(mode='replace',original='车票放在桌上。',text='车票压在书下。'))
        out=self.book.decide(self.notice[0][1],True)
        self.assertEqual(out['body'],body.replace('车票放在桌上。','车票压在书下。'))

    def test_ambiguous_anchor_blocked(self):
        self.seed('早上，早上。')
        self.run_tool(wt.CONTEXT,{})
        self.assertFalse(self.turn.call(wt.PROPOSE,dict(mode='replace',original='早上',text='x'),self.stop)['ok'])
        self.assertFalse(self.book.read()['pending'])

    def test_stale_revision(self):
        first=self.seed()
        self.run_tool(wt.CONTEXT,{})
        self.seed('另一版')
        self.assertFalse(self.turn.call(wt.PROPOSE,dict(mode='replace',text='迟到'),self.stop)['ok'])
        self.assertRaises(ValueError,self.book.save,first['rev'],fields(first))

    def test_outline_rollback_independent(self):
        d=self.seed(notes='人物｜客人')
        self.run_tool(wt.CONTEXT,{})
        self.run_tool(wt.PLAN,dict(sections=[dict(heading='开头',aim='铺垫')],notes=['[ ] 寄信']))
        new=self.book.decide(self.notice[0][1],True)
        self.assertEqual(new['body'],d['body'])
        self.assertIn('铺垫',new['outline'])
        self.assertIn('人物',new['notes'])
        p=self.book.restore(new['rev'],new['history'][0]['id'])
        self.assertEqual(self.book.read()['outline'],new['outline'])
        self.assertEqual(fields(self.book.decide(p['id'],True)),fields(d))

    def test_cancelled_and_rejected(self):
        d=self.seed()
        self.run_tool(wt.CONTEXT,{'part':'tail'})
        self.stop.set()
        self.assertFalse(self.turn.call(wt.PROPOSE,dict(mode='append',text='新'),self.stop)['ok'])
        self.stop.clear()
        self.run_tool(wt.PROPOSE,dict(mode='append',text='新增'))
        self.assertEqual(fields(self.book.decide(self.notice[0][1],False)),fields(d))

    def test_multiple_sessions_and_restart(self):
        c=self.owner()
        d=c.writer.load()
        sid=c.sessionId
        self.assertTrue(c.writer.save(sid,d['rev'],{**fields(d),'title':'文稿','body':'保留'},False))
        self.assertTrue(c.store.load_session(sid))
        self.assertTrue(c.writer.collect('新段'))
        ident=c.writer.pendingId
        c.newSession()
        self.assertFalse(c.writer.pendingId)
        self.assertFalse(c.writer.decide(ident,True))
        again=self.owner()
        again.selectSession(sid)
        self.assertEqual(again.writer.pendingId,ident)
        self.assertTrue(again.writer.decide(ident,True))
        self.assertEqual(again.writer.load()['body'],'保留\n\n新段')

    def test_rules_locations_markup(self):
        data='🌦️ 天空是是蓝色的。。\n# 预报\n“真的的”\n' + chr(96)*3+'md\n### code\n是是\n'+chr(96)*3+'\n'
        report=prose.inspect(data)
        self.assertEqual([h['label'] for h in report['headings']],['预报'])
        self.assertEqual([i['rule'] for i in report['issues']],['重复用字','重复标点'])
        for i in report['issues']:
            a,b=prose.offsets(data,i['start'],i['end'])
            self.assertEqual(data[a:b],i['quote'])
        self.assertEqual(prose.count('你好，Revon 3.5!'),4)

    def test_review_and_risks(self):
        d=self.seed(locked='海棠')
        r=self.run_tool(wt.CHECK,dict(before='海棠预计在 2028 年引用《山》',text='确定在 2030 年引用《水》',goal=12))
        self.assertEqual(len(r['risks']),4)
        self.assertEqual(self.book.read(),d)
        self.assertEqual(r['delta'],r['words']-12)

    def test_metadata_not_sent(self):
        f={'span':[0,2],'rev':'local','action':'replace','selection':True}
        m=ChatMessage('user','改写',writer_focus=f)
        self.assertNotIn('writer_focus',m.to_dict())
        self.assertEqual(ChatMessage.from_session_dict(m.to_session_dict()).writer_focus,f)

    def test_import_export_and_escape(self):
        c=self.owner()
        in_path=self.home/'a.md'
        txt='# 标题\n\n原稿 <img src="file:///example">。\n'
        in_path.write_text(txt,encoding='utf8')
        self.assertTrue(c.writer.importText(QUrl.fromLocalFile(str(in_path))))
        self.assertFalse(c.writer.load()['body'])
        self.assertTrue(c.writer.decide(c.writer.pendingId,True))
        self.assertEqual(c.writer.load()['body'],txt)
        out=self.home/'copy.txt'
        self.assertTrue(c.writer.exportText(QUrl.fromLocalFile(str(out)),txt))
        self.assertEqual(out.read_text(encoding='utf8'),txt)
        self.assertEqual(in_path.read_text(encoding='utf8'),txt)
        self.assertFalse(c.writer.importText(QUrl('https://example.org/file.md')))
        self.assertFalse(c.writer.exportText(QUrl.fromLocalFile(str(self.home/'bad.exe')),txt))
        self.assertTrue(c.writer.collect('<img src="image">'))
        c.writer.decide(c.writer.pendingId,False)
        book=c.writer.book()
        d=book.read()
        book.propose(d['rev'],'replace','test',text='new <script>test</script>')
        rev=preview(book.read())
        self.assertNotIn('<img',rev['left']);self.assertNotIn('<script>',rev['right'])

    def test_corrupt_kept_and_history_limit(self):
        for i in range(17):
            d=self.seed('文稿 '+str(i))
            self.book.save(d['rev'],fields(d),label='测试')
        self.assertEqual(len(self.book.read()['history']),12)
        self.book.path.write_text('invalid',encoding='utf8')
        self.assertRaises(ValueError,self.book.read)
        self.assertEqual(self.book.path.read_text(encoding='utf8'),'invalid')

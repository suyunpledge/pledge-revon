"""Writer reference library tests, using only disposable data."""
from pathlib import Path
import json
import tempfile
import threading
from unittest.mock import patch
import unittest
from PySide6.QtCore import QUrl
from qt_frontend._test_app import APP
from qt_frontend import writer_lore as lore,writer_tools as wt
from qt_frontend.writer_book import Book,fields
from qt_frontend.controller import ChatController
from qt_frontend.test_backend import until
from revon_client import ChatMessage,RevonGatewayClient,CompletionResult


class LoreTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.home=Path(temp.name)
        self.lib=lore.Library(self.home,'alpha')
        self.cancel=threading.Event()
        self.book=Book(self.home,'alpha')

    def edit(self,action,**raw):
        return self.lib.change(self.lib.read()['rev'],action,raw)

    def add(self,name='白栎',text='山海邮局的夜班投递员。只用绿墨水写回执。',**other):
        return self.edit('save',name=name,text=text,**other)['docs'][0]

    def owner(self):
        c=ChatController(self.home)
        c.templates.select('writer')
        c._prompt_hint.start=lambda *_a,**_k:None
        self.addCleanup(lambda:(c.shutdown(),c.deleteLater(),APP.processEvents()))
        return c

    def test_crud_aliases_and_revisions(self):
        first=self.add(kind='人物',keywords='百灵，Traveler')
        state=self.lib.read()
        self.assertEqual(lore.search(state,'百灵在做什么')[0][0]['name'],'白栎')
        self.assertEqual(lore.search(state,'a traveler')[0][0]['name'],'白栎')
        self.assertRaises(ValueError,self.add,kind='人物',text='另一个版本')
        new=self.add(name='白栎',kind='人物',text='夜班结束，调入档案馆。',id=first['id'])
        self.assertEqual(new['id'],first['id'])
        self.assertFalse(lore.search(self.lib.read(),'百灵')[0])
        self.assertRaises(ValueError,self.lib.change,state['rev'],'delete',{'id':first['id']})
        self.assertEqual(self.edit('delete',id=first['id'])['docs'],[])

    def test_chapter_and_overlap(self):
        source='# 第一站\n'+'甲'*1300+'\n第二章　归来\n一枚紫铜印章。'
        chunks=list(lore.chunks(source))
        self.assertGreaterEqual(len(chunks),4)
        self.assertTrue(all(len(v[2])<=540 for v in chunks))
        self.assertTrue(chunks[-1][1].startswith('第二章'))
        self.assertEqual(chunks[0][2][-40:],chunks[1][2][:40])
        self.add(text=source)
        hits,_=lore.search(self.lib.read(),'印章')
        self.assertIn('归来',hits[0]['heading'])

    def test_private_never_retrieved_even_with_reranking(self):
        self.add(text='机密标识NEVER',mode='private',keywords='百灵')
        self.add(name='铜钥匙',text='钥匙上有百灵的刻字。')
        d=self.lib.read()
        d['semantic']=True
        with patch.object(lore,'_vectors',return_value=[.95]) as v:
            for manual in (True,False):
                hits,_=lore.search(d,'百灵',manual=manual)
                self.assertEqual(len(hits),1)
                self.assertNotIn('NEVER',str(hits))
                self.assertNotIn('NEVER',str(v.call_args))

    def test_profile_global_toggle_and_pinned(self):
        self.add(mode='pin')
        self.edit('settings',auto=True,semantic=False,profile={'perspective':'第一人称','targetWordsWan':8})
        rows=lore.for_turn(self.home,'alpha','完全无关',None)
        self.assertEqual(len(rows),2)
        self.assertIn('第一人称',rows[0]['text'])
        self.assertTrue(rows[1]['pinned'])
        self.edit('settings',auto=False,semantic=False,profile={})
        self.assertFalse(lore.for_turn(self.home,'alpha','白栎',None))
        self.assertTrue(lore.search(self.lib.read(),'白栎',manual=True)[0])

    def test_bounded_and_local_default(self):
        for i in range(7):self.add(name='书信'+str(i),text='投递信件'+str(i)+'。'+'里'*800)
        with patch.object(lore,'_vectors',side_effect=AssertionError('model should not start')):
            hits,_=lore.search(self.lib.read(),'投递信件')
        self.assertEqual(len(hits),5)
        self.assertLessEqual(sum(len(h['text']) for h in hits),2700)
        self.assertLessEqual(max(sum(r['id']==h['id'] for r in hits) for h in hits),2)

    def test_semantic_unavailable_does_not_block(self):
        self.add()
        with patch.object(lore,'_vectors',side_effect=TimeoutError):
            hits,mode=lore.search(self.lib.read(),'白栎',semantic=True)
        self.assertTrue(hits)
        self.assertIn('本地检索',mode)

    def test_proposal_never_auto_accepted(self):
        calls=[]
        turn=wt.WriterTurn(self.book,None,lambda *_:None,self.lib,lambda *a:calls.append(a))
        r=turn.call(wt.LORE,{'action':'propose','name':'海岸','kind':'地点','text':'雨夜出现的灯塔。'},self.cancel)
        self.assertTrue(r['ok'],r)
        self.assertFalse(lore.search(self.lib.read(),'灯塔')[0])
        self.assertFalse(self.lib.read()['docs'])
        self.assertEqual(calls[0][0],'alpha')
        key=calls[0][1]
        self.assertRaises(ValueError,self.edit,'discard',pending='bad')
        self.add('灯塔','天黑时点亮。',pending=key,kind='地点')
        self.assertFalse(self.lib.read()['pending'])
        self.assertEqual(self.lib.read()['docs'][0]['name'],'灯塔')
        self.assertRaises(ValueError,self.add,'again','another',pending=key)
        self.assertFalse(turn.call(wt.LORE,{'action':'delete','name':'灯塔'},self.cancel)['ok'])

    def test_old_notes_and_manuscript_unchanged(self):
        d=self.book.read()
        self.book.save(d['rev'],{**fields(d),'notes':'旧笔记','body':'林澜。'})
        original=self.book.path.read_bytes()
        self.add()
        self.assertEqual(self.book.path.read_bytes(),original)
        self.assertNotEqual(self.book.path,self.lib.path)
        self.assertFalse(lore.Library(self.home,'beta').read()['docs'])

    def test_corrupt_database_not_overwritten(self):
        self.add()
        self.lib.path.write_text('{oops',encoding='utf8')
        self.assertRaises(ValueError,self.lib.change,'new','save',{'name':'x','text':'new'})
        self.assertEqual(self.lib.path.read_text('utf8'),'{oops')

    def test_file_import_and_portable_copy(self):
        c=self.owner()
        s=c.writer.library
        def url(p):return QUrl.fromLocalFile(str(p))
        f=self.home/'人物.md'
        f.write_text('# 夜班\n邮局的投递员。','utf8')
        src=s.importFile(url(f))
        self.assertEqual(src['name'],'人物')
        self.assertFalse(s.load()['docs'])
        state=s.change(c.sessionId,'new','save',src)
        self.assertEqual(len(state['docs']),1)
        sid=c.sessionId
        self.assertTrue(c.store.load_session(sid))
        out=self.home/'backup.json'
        self.assertTrue(s.exportFile(url(out)))
        c.newSession()
        self.assertFalse(s.load()['docs'])
        self.assertEqual(s.importFile(url(out))['count'],1)
        self.assertFalse(s.change(sid,'new','merge',{}))
        saved=s.change(c.sessionId,'new','merge',{})
        self.assertEqual(saved['docs'][0]['name'],'人物')
        self.assertFalse(s.importFile(QUrl('https://example.org/x.md')))
        self.assertFalse(s.exportFile(url(self.home/'test.exe')))
        f=self.home/'settings.json'
        f.write_text(json.dumps({'perspective':'第一人称','targetWordsWan':22,'goldenFinger':'使用须付代价'}),'utf8')
        self.assertEqual(s.importFile(url(f))['profile']['targetWordsWan'],'22')
        self.assertFalse(s.store().read()['profile']['perspective'])

    def test_no_overwrite_on_bundle_conflict(self):
        self.add('甲','一')
        old=self.lib.path.read_bytes()
        self.assertRaises(ValueError,self.edit,'merge',format=lore.FORMAT,docs=[{'name':'乙','text':'三'},{'name':'甲','text':'二'}])
        self.assertEqual(self.lib.path.read_bytes(),old)

    def test_merge_requires_matching_name_and_retains_privacy(self):
        first=self.add('许砚','编辑档案',keywords='老许',kind='人物',mode='private')
        self.assertRaises(ValueError,self.edit,'append',appendTo=first['id'],name='新作者',text='记录',kind='人物')
        p=self.edit('suggest',name='许砚',kind='人物',keywords='许先生',text='住在城东。')['pending']
        merged=self.edit('append',appendTo=first['id'],name='许砚',kind='人物',keywords='许先生',
                         text='住在城东。',pending=p['id'],mode='auto')
        self.assertEqual(len(merged['docs']),1)
        row=merged['docs'][0]
        self.assertEqual(row['mode'],'private')
        self.assertEqual(row['keywords'],'老许，许先生')
        self.assertIn('编辑档案',row['text'])
        self.assertIn('住在城东',row['text'])
        self.assertFalse(merged['pending'])
        self.assertFalse(lore.search(merged,'许砚')[0])

    def test_selection_requires_source_and_equal_revision(self):
        d=self.book.read()
        d=self.book.save(d['rev'],{**fields(d),'body':'未选中。白栎夜班。结束。'})
        focus=dict(action='lore',source='body',rev=d['rev'],span=(4,9),selection=True,libraryRev='new')
        turn=wt.WriterTurn(self.book,focus,lambda *a:None,self.lib)
        suggestion=dict(action='propose',name='白栎',kind='人物',text='夜班')
        self.assertFalse(turn.call(wt.LORE,suggestion,self.cancel)['ok'])
        selected=turn.call(wt.CONTEXT,{},self.cancel)
        self.assertEqual(json.loads(selected['content'])['excerpt'],'白栎夜班。')
        self.add('别的条目','内容')
        self.assertFalse(turn.call(wt.LORE,suggestion,self.cancel)['ok'])
        self.assertFalse(self.lib.read()['pending'])

    def test_turn_snapshots_not_replayed_as_prompt(self):
        m=ChatMessage('user','提问',writer_refs=[{'text':'唯一片段','name':'test'}])
        self.assertNotIn('writer_refs',m.to_dict())
        self.assertNotIn('唯一片段',str(m.to_dict()))
        self.assertEqual(ChatMessage.from_session_dict(m.to_session_dict()).writer_refs,m.writer_refs)

    def test_writing_action_matches_selected_material(self):
        self.add(keywords='百灵')
        d=self.book.read()
        d=self.book.save(d['rev'],{**fields(d),'body':'百灵。'+'雨'*800})
        self.assertTrue(lore.for_turn(self.home,'alpha','精简',{'selection':True,'span':(0,3),'action':'replace'}))
        self.assertFalse(lore.for_turn(self.home,'alpha','续写',{'selection':False,'span':(0,803),'action':'append'}))

    def test_automatic_injection_scoped_and_not_sent_when_disabled(self):
        c=self.owner()
        c._connected=True;c._model='test'
        c.tool_authorizer=lambda:lambda *a:{}
        c.mcp_tools=c.chat_mcp_tools=lambda:wt.bind(({},None),c)
        for mode,enabled in [('chat',True),('work',True),('work',False)]:
            c.newSession();c.setConversationMode(mode)
            s=c.writer.library
            d=s.change(c.sessionId,'new','save',dict(name='白栎',text='邮箱是绿色的。',keywords='百灵'))
            self.assertTrue(d,s.error)
            c.toolSettings._publish();c.toolSettings.setTool(wt.LORE,enabled)
            client=RevonGatewayClient(c.gateway)
            c._client=client
            client.list_tools=lambda **kw:[]
            sent=[]
            def capture(messages,tools,**kw):
                sent.append([m.to_dict() for m in messages])
                return CompletionResult('结束')
            client.stream_chat=capture
            c.draft='百灵的邮箱是什么颜色？'
            c.send()
            until(lambda:not c.busy)
            self.assertFalse(c.error,c.error)
            self.assertEqual('邮箱是绿色的。' in str(sent),enabled)
            self.assertEqual(bool(c._messages.rows[-1].get('writerRefs')),enabled)
            self.assertNotIn('邮箱是绿色的。',c._history[0].content)
            self.assertFalse(any('邮箱是绿色的。' in str(m) for m in sent[0] if m['role']=='system'))

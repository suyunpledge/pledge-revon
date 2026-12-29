"""Regression tests for model-chosen conversation cards in the real desktop tool loop."""
import json
import threading
import unittest
from copy import deepcopy
from qt_frontend import card_protocol as card,conversation
from qt_frontend import chart_files,productivity_tools
from revon import decisions
from revon_client import ChatMessage,CompletionResult


def call(name,arguments,ident):
    return {'id':'call_'+str(ident),'type':'function','function':{'name':name,'arguments':json.dumps(arguments,ensure_ascii=False)}}


def tool(name):
    return {'type':'function','function':{'name':name,'description':name,'parameters':{'type':'object','properties':{}}}}


class AutoCards(unittest.TestCase):
    def setUp(self):
        self.choice={'type':'selection','title':'想学哪一门？','options':['Python','C++']}
        self.list={'type':'todo','title':'准备','items':['纸笔','水杯']}
        self.display=[]
        self.handoffs=[]
        self.turns=[]
        self.calls=[]
        self.questions=[]

    def run_case(self,chat, *rounds, prompt='我想学编程，先让我自己选语言。', **overrides):
        owner=self
        class Client:
            def list_tools(inner,**kwargs):
                if chat and not owner.handoffs:owner.fail('Chat contacted a Work catalog')
                return [tool('keystone_show_card'),tool('show_card'),tool('keystone_read_file')]
            def stream_chat(inner,current,tools,**kwargs):
                index=len(owner.turns)
                owner.turns.append((deepcopy(current),deepcopy(tools or [])))
                if index>=len(rounds):
                    return CompletionResult('完成')
                if isinstance(rounds[index],str):return CompletionResult(rounds[index])
                return CompletionResult('',tool_calls=rounds[index])
        def on_card(args,stop):
            self.assertFalse(stop.is_set())
            row=card.normalize(args)
            self.display.append(row['type'])
            response={'status':'submitted','answer':{'options':['Python'],'custom':''}} if row['type']=='selection' else {'status':'displayed','type':row['type']}
            return {'ok':True,'content':json.dumps(response),'meta':{'source':'conversation_card','execution_state':'completed'}}
        def switch(reason,history):
            self.handoffs.append(reason)
            return 'Work launched'
        def noop(*args,**kwargs):pass
        mcp={'mcp_docs':(tool('mcp_docs'),('remote','docs'))}
        options=dict(model='local',effort=None,cancel=threading.Event(),authorize=lambda *a:self.calls.append(a),
                     on_todos=noop,on_question=lambda *a:self.questions.append(a),on_card=on_card,checkpoint=noop,chunk=noop,status=noop,next_round=noop,
                     mcp=(mcp,noop),chat_mcp=(mcp,noop) if chat else None,enter_work=switch if chat else None)
        self.messages=[ChatMessage('user',prompt)]
        self.result=conversation.run(Client(),self.messages,**{**options,**overrides})

    def names(self,i):
        return [r['function']['name'] for r in self.turns[i][1]]

    def test_chat_first_and_input_then_display(self):
        self.run_case(True,[call(card.NAME,self.choice,1)],[call('show_card',self.list,2)])
        self.assertEqual(self.display,['selection','todo'])
        self.assertFalse(self.handoffs or self.questions or self.calls)
        for i,(messages,tools) in enumerate(self.turns):
            self.assertEqual(self.names(i)[0],card.NAME)
            self.assertEqual(self.names(i).count(card.NAME),1)
            self.assertNotIn('keystone_read_file',self.names(i))
            self.assertIn('首选交互工具',messages[0].content)
            self.assertNotIn(decisions.GUIDANCE,messages[0].content)
            self.assertIn('keystone_show_card',next(t['function'] for t in tools if t['function']['name']=='ask_question')['description'])
        self.assertEqual(self.turns[0][0][0].content,self.turns[2][0][0].content)
        self.assertIn('Python',self.turns[1][0][-1].content)
        self.assertNotIn('卡片',self.turns[0][0][-1].content)

    def test_work_first_step_adapter(self):
        self.run_case(False,[call(card.NAME,self.list,1)],step_plan=True,prompt='整理明天要带的东西。')
        self.assertEqual(self.names(0)[0],card.NAME)
        self.assertIn('keystone_read_file',self.names(0))
        self.assertEqual(self.names(0).count(card.NAME),1)
        self.assertIn('你在 Work',self.turns[0][0][0].content)
        self.assertNotIn('首选交互工具',self.turns[0][0][0].content)
        self.assertEqual(self.display,['todo'])
        self.assertFalse(self.calls)

    def test_chat_then_work_same_turn(self):
        self.run_case(True,[call(card.NAME,self.choice,1)],[call(conversation.ENTER_WORK,{'reason':'读取项目文件'},2)],
                      [call(card.NAME,self.list,3)],step_plan=True)
        self.assertEqual(self.handoffs,['读取项目文件'])
        self.assertEqual(self.display,['selection','todo'])
        self.assertEqual(self.names(2)[0],card.NAME)
        self.assertIn('你在 Work',self.turns[2][0][0].content)
        self.assertNotIn('你在 Chat',self.turns[2][0][0].content)
        self.assertIn('keystone_read_file',self.names(2))
        self.assertFalse(self.calls)

    def test_card_host_independent_from_gateway(self):
        self.run_case(True,[call(card.NAME,self.choice,1)],authorize=None,enter_work=None,on_todos=None,on_question=None)
        self.assertEqual(self.names(0),[card.NAME])
        self.assertNotIn('keystone_enter_work',self.turns[0][0][0].content)
        self.assertEqual(self.display,['selection'])

    def test_disabled_never_reveals_card_or_routes(self):
        self.run_case(False,[call(card.NAME,self.choice,1)],tool_filter=lambda name:name!=card.NAME)
        self.assertNotIn(card.NAME,self.names(0))
        self.assertFalse(self.display or self.calls)
        self.assertIn(decisions.GUIDANCE,self.turns[0][0][0].content)
        self.assertNotIn(card.NAME,self.turns[0][0][0].content)
        self.assertFalse(json.loads(self.turns[1][0][-1].content)['ok'])

    def test_master_switch(self):
        self.run_case(True,tools_enabled=False)
        self.assertEqual(self.names(0),[])
        self.assertNotIn(card.NAME,self.turns[0][0][0].content)
        self.assertFalse(self.display)

    def test_plain_text_is_not_forced(self):
        self.run_case(True,'只用文字回答。',prompt='用文字说说 todo 清单、选择题和图表分别适合什么场景。')
        self.assertFalse(self.display or self.handoffs)
        self.assertEqual(self.result.text,'只用文字回答。')
        self.assertEqual(len(self.turns),1)

    def test_duplicate_suppressed_only_in_current_run(self):
        self.run_case(False,[call(card.NAME,self.choice,1)],[call(card.NAME,dict(reversed(list(self.choice.items()))),2)],
                     [call(card.NAME,self.list,3)],[call(card.NAME,self.list,4)])
        self.assertEqual(self.display,['selection','todo'])
        self.assertTrue(json.loads(self.turns[2][0][-1].content)['meta']['reused'])
        self.assertIn('Python',self.turns[2][0][-1].content)
        self.assertEqual([m.tool_call_id for m in self.messages if m.role=='tool'],['call_1','call_2','call_3','call_4'])

    def test_two_task_decisions_wait_for_separate_calls(self):
        self.run_case(True,[call(card.NAME,self.choice,1),call('ask_question',{'question':'选择？'},2)])
        self.assertFalse(self.display or self.questions or self.calls)
        self.assertTrue(all(not json.loads(m.content)['ok'] for m in self.messages if m.role=='tool'))
        self.assertEqual(len(self.turns),2)

    def test_visual_only_does_not_replace_execution(self):
        self.run_case(True,[call(card.NAME,{'type':'artifact','title':'计数器','content':'<button>+1</button>'},1)],
                     prompt='做个能点击的计数器。')
        self.assertFalse(self.handoffs or self.calls)
        self.assertEqual(self.display,['artifact'])
        self.assertNotIn('keystone_read_file',self.names(1))

    def test_chart_preserves_axes_and_gaps(self):
        for kind in ('bar','line','scatter'):
            d=chart_files.inline_chart(dict(kind=kind,title='t',x=[-1,0,4],y=[3,7,5]))['option']
            self.assertEqual(d['series'][0]['data'],[[-1,3],[0,7],[4,5]])
        o=chart_files.inline_chart(dict(kind='function',title='sqrt x',expression='sqrt(x)',x_min=-2,x_max=2))['option']
        self.assertIsNone(o['series'][0]['data'][0][1])
        self.assertEqual(o['series'][0]['type'],'line')
        json.dumps(o,allow_nan=False)
        a=chart_files.inline_chart(dict(kind='line',title='t',x=['甲','乙'],y=[2,3]))['option']
        self.assertEqual(a['xAxis']['data'],['甲','乙'])
        self.assertEqual(a['series'][0]['data'],[2,3])

    def plot_test(self,interactive=None,enabled=True,ok=True):
        args=dict(kind='line',title='t',x=['A','B'],y=[1,4])
        if interactive is not None:args['interactive']=interactive
        def dispatch(target,params,stop):
            self.assertNotIn('interactive',params)
            return dict(ok=ok,content='PNG',meta=dict(attachment='ok.png',execution_state='completed' if ok else 'not_started'))
        catalog=productivity_tools.with_productivity(({},None),'')[0]
        self.run_case(True,[call('keystone_plot_chart',args,1)],
                      chat_mcp=(catalog,dispatch),tool_filter=lambda n:enabled or n!=card.NAME)
        self.assertNotIn('interactive',productivity_tools.CATALOG['plot_chart'][2]['properties'])
        return json.loads(self.turns[1][0][-1].content)

    def test_legacy_chart_has_inline_view_and_attachment(self):
        response=self.plot_test()
        self.assertTrue(response['meta']['inline_chart'])
        self.assertEqual(response['meta']['attachment'],'ok.png')
        self.assertEqual(self.display,['chart'])

    def test_explicit_png_only(self):
        self.assertTrue(self.plot_test(False)['ok'])
        self.assertFalse(self.display)

    def test_hidden_chart_stays_hidden(self):
        self.assertTrue(self.plot_test(enabled=False)['ok'])
        self.assertFalse(self.display)

    def test_failed_plot_does_not_grow_card(self):
        self.assertFalse(self.plot_test(ok=False)['ok'])
        self.assertFalse(self.display)

    def test_native_checkbox_labels(self):
        task=card.normalize({**self.list,'items':['☐ A','- [ ] B','- [x] C','☑ D','[b] E']})
        self.assertEqual(task['items'],['A','B','C','D','[b] E'])
        self.assertEqual(task['checked'],[2,3])

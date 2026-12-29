"""Interaction state, resilience, data pages and native fallback contracts."""
import json
from pathlib import Path
import tempfile
import unittest
from qt_frontend import card_protocol as cp
from qt_frontend._test_app import APP
from qt_frontend.controller import ChatController
from qt_frontend.rich_view import RichRenderer

class Recovery(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)

    def controller(self):
        controller=ChatController(Path(self.tmp.name))
        def close():
            controller.shutdown()
            controller.deleteLater()
            APP.processEvents()
        self.addCleanup(close)
        return controller

    def test_view_values_local_only(self):
        c=self.controller()
        f=c.cards.feed(c.sessionId,'1'*32)
        other=c.cards.feed(c.sessionId,'2'*32)
        f.saveView('a'*32,{'r':10})
        self.assertEqual(f.viewState('a'*32),{'r':10})
        self.assertFalse(other.viewState('a'*32))
        f.saveView('a'*32,{'r':'bad'})
        self.assertEqual(f.viewState('a'*32),{'r':10})
        f._save()
        self.assertNotIn('"r"',f.path.read_text('utf8'))
        self.assertFalse(c._history)
        c.newSession()
        f.saveView('a'*32,{'r':3})
        self.assertEqual(f.viewState('a'*32),{'r':10})

    def test_history_survives_unreadable_card(self):
        c=self.controller()
        ident='4'*32
        from qt_frontend.chat_cards import _scope
        path=c.cards.path/(_scope(c.sessionId,ident)+'.json')
        path.parent.mkdir(exist_ok=True,parents=True)
        path.write_text(json.dumps({'cards':[{'cardId':'3'*32,'title':'Damaged','type':'chart','option':{'series':[]}},
                  {'cardId':'5'*32,'title':'OK','type':'todo','items':['one'],'phase':'display'}]}),encoding='utf8')
        f=c.cards.feed(c.sessionId,ident)
        self.assertTrue(f.error)
        self.assertEqual(f.rows[0]['title'],'OK')

    def test_fenced_artifact_preserves_nested_markdown(self):
        body='const text = "'+chr(96)*3+'";'
        fence=chr(96)*3
        r=cp.normalize(dict(title='JS',type='artifact',content=fence+'js\n'+body+'\n'+fence))
        self.assertEqual(r['language'],'javascript')
        self.assertEqual(r['content'],body)
        self.assertIn(chr(96)*4+'monaco',cp.visual(r)['markdown'])
        self.assertRaises(ValueError,cp.normalize,dict(type='artifact',title='a',content='~~~html\n  \n~~~'))

    def test_axis_defaults_and_serialized_options(self):
        raw={'series':{'type':'line','data':[2,4,6]}}
        for v in (raw,json.dumps(raw),'~~~json\n'+json.dumps(raw)+'\n~~~',{'option':raw}):
            spec=cp.normalize(dict(type='chart',title='line',option=v))
            o=json.loads(spec['content'])
            self.assertEqual(o['xAxis']['data'],[1,2,3])
            self.assertEqual(o['series'],raw['series'])
            self.assertEqual(o['yAxis']['type'],'value')
            self.assertEqual(cp.normalize(spec),spec)
        self.assertNotIn('xAxis',raw)

    def test_bad_chart_shapes_return_fixable_error(self):
        for s in (None,[],[None],['oops'],[{'type':'bar','data':[]}],[{'type':'line','data':'abc'}],[{'data':[4,5]}]):
            with self.subTest(s=s):
                with self.assertRaises(ValueError):cp.normalize(dict(title='A',type='chart',option={'series':s}))

    def test_chart_page_preserves_raw_numbers_and_labels(self):
        spec=cp.normalize(dict(type='chart',title='A',option=dict(
              xAxis=list('ABCDEF'),yAxis={'name':'km'},series=[{'name':'distance','type':'line','data':[0,2,None,4,1,7]},
                {'name':'yesterday','type':'bar','data':[21,22]}])))
        first=cp.chart_page(spec['content'],0)
        self.assertEqual(first['rows'][0],{'label':'A','value':'0','group':'distance · km'})
        self.assertEqual(first['rows'][2]['value'],'—')
        self.assertTrue(first['more'])
        page=cp.chart_page(spec['content'],1)
        self.assertEqual(page['first'],6)
        self.assertEqual([r['label'] for r in page['rows']],['F','A','B'])
        self.assertFalse(page['more'])
        self.assertEqual(cp.chart_page(spec['content'],9),page)

    def test_scatter_and_pie(self):
        for data in ([[4,8]],[{'name':'4','value':8}]):
            table=cp.chart_page(json.dumps({'series':{'type':'scatter','data':data}}),0)
            self.assertEqual((table['rows'][0]['label'],table['rows'][0]['value']),('4','8'))

    def test_cached_series_stays_correct(self):
        spec=cp.normalize(dict(type='calculator',title='cost',formula='price*count',
                 fields=[dict(name='price',label='price',default=5),dict(name='count',label='count',default=3)]))
        cp._curve.cache_clear()
        a=cp.calculate(spec,{})
        b=cp.calculate(spec,{'price':10})
        d=cp.calculate(spec,{'price':10,'count':2})
        self.assertEqual(a['points'],b['points'])
        self.assertEqual(cp._curve.cache_info().hits,1)
        self.assertEqual(d['value'],20)
        self.assertNotEqual(b['points'],d['points'])
        b['points'][0]=999
        self.assertEqual(cp.calculate(spec,{})['points'][0],0)

    def test_minimal_browser_use_for_card_explanations(self):
        r=RichRenderer(None,Path(self.tmp.name))
        for text in ['**结果**','使用 '+chr(96)+'a'+chr(96)+'。','- x\n- y']:
            self.assertFalse(r.browserRequired(text,True))
            self.assertTrue(r.browserRequired(text,False))
        for text in ['[abc](https://example.org)','$$x$$','**x**\n\na|b\n---|---\n1|2',chr(96)*3+'mermaid\na-->b\n'+chr(96)*3]:
            self.assertTrue(r.browserRequired(text,True))
        self.assertIsNone(r._profile)

    def test_number_error_identifies_the_exact_control(self):
        spec=cp.normalize(dict(type='form',title='numbers',fields=[dict(type='number',name='minutes',label='每日分钟')]))
        for v in ('wrong','NaN','Infinity'):
            with self.assertRaisesRegex(ValueError,'「每日分钟」'):cp.validate(spec,{'minutes':v})

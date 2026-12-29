import unittest, math, json
from qt_frontend import card_protocol as cp
from qt_frontend.math_tools import evaluate
from qt_frontend.chat_cards import describe


def calc(formula="pi*r^2",name="r",**changes):
    return dict(type='calculator',title='实时试算',formula=formula,fields=[
        dict(name=name,type='slider',label='半径',min=0,max=20,step=.5,default=5)]) | changes

class Polish(unittest.TestCase):
    def test_circle_drag_curve(self):
        card=cp.normalize(calc())
        base=cp.calculate(card,{})
        drag=cp.calculate(card,{'r':10})
        self.assertAlmostEqual(base['value'],25*math.pi)
        self.assertAlmostEqual(drag['value'],4*base['value'])
        self.assertAlmostEqual(drag['points'][20],drag['value'])
        self.assertEqual(cp.normalize(card),card)

    def test_two_inputs_live(self):
        spec=cp.normalize(dict(type='calculator',title='人均',formula='cost/n',
             fields=[dict(name='cost',label='费用',min=0,max=100000,default=300),dict(name='n',label='人数',min=1,max=30,default=6)]))
        self.assertEqual(cp.calculate(spec,{})['value'],50)
        self.assertEqual(cp.calculate(spec,{'cost':420})['value'],70)
        self.assertEqual(cp.calculate(spec,{'n':3})['value'],100)
        self.assertEqual(len(cp.calculate(spec,{})['points']),65)
        self.assertRaises(ValueError,cp.calculate,spec,{'cost':-40})

    def test_math_limits_and_incomplete_inputs(self):
        for bad in ("pi*radius", "r.real", "r[0]", "unknown(r)", "r and 3", "r/0","sqrt(-r)","r^1e15"):
            with self.subTest(bad=bad):
                self.assertRaises((ArithmeticError,ValueError),cp.normalize,calc(bad))
        self.assertRaises(ValueError,cp.normalize,calc('r+1',fields=[]))
        self.assertRaises(ValueError,cp.normalize,calc('pi*pi','pi'))
        self.assertRaises(ValueError,cp.normalize,calc('test.a','test.a'))
        self.assertRaises(ValueError,cp.normalize,calc('z+2','r'))

    def test_undefined_breaks_curve(self):
        card=cp.normalize(calc('1/(r-10)'))
        result=cp.calculate(card,{'r':10})
        self.assertIsNone(result['value'])
        self.assertIsNone(result['points'][20])
        json.dumps(result,allow_nan=False)

    def test_existing_math_capability(self):
        self.assertEqual(evaluate({'expression':'x^2','x_values':[2,4]})['y'],[4,16])
        self.assertRaises(ValueError,evaluate,{'expression':'r+1'})

    def test_count_ignores_durations_and_ranges(self):
        for txt in ['准备一周学习清单','每天三项练习清单','约三至五项清单','至少三项购物清单','清单里包含两个时间段','七天计划','每周分别一份三项清单','0条清单','130项清单','3项清单与5项清单']:
            self.assertIsNone(cp.explicit_todo_count(txt),txt)
        for txt,count in [('一周学习安排，先收集每天可用的分钟数，给一份三项练习清单。',3),
                          ('清单共 12 条',12),('两项购物清单',2),('二十一项待办清单',21)]:
            self.assertEqual(cp.explicit_todo_count(txt),count)

    def test_bad_count_not_published(self):
        from .test_auto_cards import AutoCards,call
        c=AutoCards()
        c.setUp()
        payload={'type':'todo','title':'周末','items':['甲','乙']}
        c.run_case(True,[call(cp.NAME,payload,1)],[call(cp.NAME,{**payload,'items':['甲','乙','丙']},2)],prompt='做一个三项任务清单')
        self.assertEqual(c.display,['todo'])
        self.assertFalse(json.loads(c.turns[1][0][-1].content)['ok'])
        self.assertTrue(json.loads(c.turns[2][0][-1].content)['ok'])
        self.assertEqual(c.turns[0][1][0]['function']['parameters']['properties']['items']['maxItems'],3)
        self.assertEqual(cp.SCHEMA['function']['parameters']['properties']['items']['maxItems'],30)

    def test_summary(self):
        r=describe({'type':'form','fields':[{'label':'分钟','name':'m'},{'label':'练习','name':'quiz'}]},
                    dict(status='submitted',answer={'m':30.0,'quiz':True}))
        self.assertIn('30',r)
        self.assertNotIn('30.0',r)
        self.assertIn('是',r)

    def test_fenced_calculator(self):
        f=chr(96)*3
        v=cp.extract(f+'calculator\n'+json.dumps(calc())+'\n'+f)
        self.assertEqual(v['items'][0]['phase'],'draft')
        self.assertEqual(v['items'][0]['type'],'calculator')
        self.assertNotIn('calculator',cp.INTERACTIVE)

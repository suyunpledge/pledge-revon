"""Typed display payloads. Nothing here grants tool, filesystem or process authority."""
from __future__ import annotations
import difflib
from functools import lru_cache
import json
import math
import re
from hashlib import sha256
from revon.secrets import redact

NAME = 'keystone_show_card'
INTERACTIVE = ('selection','form','diff')
TYPES = (*INTERACTIVE,'progress','todo','chart','calculator','file','model','agent','artifact')
SUFFIXES = ('txt','md','csv','json','html','css','js','py','ts','svg','xml','cpp','yaml','yml','log')
SCHEMA={'type':'function','function':{'name':NAME,
    'description':('主动在当前对话内生成并展示可操作的回答，用户无需事先指定格式。'
       '单独调用 selection（options 字符串列表）、form（fields 字段列表）、diff（before、after）会等待用户作答。'
       '直接展示用 todo（items）、chart（option）、artifact（content）、file（仅纯文本文件）、progress（同标题更新 percent）。'
       'calculator 用 1 到 4 个滑块和 formula 即时计算，可多次调节。model、agent 展示本机控制面板。只负责交互，不能授权操作。'),
    'parameters':{'type':'object','additionalProperties':False,'required':['type','title'],'properties':{
       'type':{'type':'string','enum':list(TYPES)},'title':{'type':'string','maxLength':100},
       'description':{'type':'string','maxLength':500},
       'options':{'type':'array','minItems':1,'maxItems':12,'items':{'type':'string','maxLength':160}},
       'multiple':{'type':'boolean','description':'允许多选，默认单选。'},
       'allowCustom':{'type':'boolean','description':'允许另填回答，默认开启。'},
       'fields':{'type':'array','minItems':1,'maxItems':14,'items':{'type':'object','properties':{
           'name':{'type':'string'},'label':{'type':'string'},'type':{'type':'string','enum':['text','textarea','number','select','slider','checkbox']},
           'required':{'type':'boolean'},'options':{'type':'array','items':{'type':'string'}},
           'min':{'type':'number'},'max':{'type':'number'},'step':{'type':'number'},'default':{}},'required':['name','label','type']}},
       'formula':{'type':'string','description':'calculator 算术表达式，如 pi*r^2 或 (cost+fee)/people。变量对应 fields 的英文 name，type=slider，提供 min、max、step、default，单位写在 label。'},
       'resultLabel':{'type':'string','description':'计算结果名称，如圆的面积。'},
       'unit':{'type':'string','description':'结果单位，如 cm²、元。'},
       'items':{'type':'array','minItems':1,'maxItems':30,'items':{'type':'string','maxLength':350}},
       'percent':{'type':'number','minimum':0,'maximum':100},
       'name':{'type':'string','description':'纯文本文件名或补丁标题，不接受本机路径、Word、Excel、PPT。'},
       'before':{'type':'string'},'after':{'type':'string'},
       'content':{'type':'string','description':'file 文本、artifact 源码或 chart 的 JSON 字符串。'},
       'language':{'type':'string','enum':['html','javascript']},
       'option':{'type':'object','description':'ECharts JSON 配置，必须有 series 数组，直接使用用户提供或已核实的数据。'}}}}}

# These instructions are stable for a given mode. The model chooses the presentation
# from the whole conversation. No keyword routing or extra classification request.
_CHAT = ('你在 Chat。keystone_show_card 是 Chat 的首选交互工具。'
         '只要用户能从点击、填写、勾选、探索数据或动手演示中获益，就直接调用它，无需用户提及卡片或先征求同意。'
         '在 Chat 内即可生成交互页面、图表和可下载的纯文本。用户要生成 Word、Excel 或 PPT 时须使用办公助手的附件工具，'
         '不能用 file、CSV、HTML 或下载按钮模拟这些文件。专业任务需要转交时先申请转交。')
_WORK = ('你在 Work。主动用 keystone_show_card 让用户作出选择、配置任务、比较方案或操作结果，'
         '无需用户指定卡片。先复用已知信息与工具结果。展示卡片不能代替用户要求的实际操作、文件交付和核验。'
         '需要用户一次提供多项参数时，直接调用 type="form" 并给出 fields，避免逐条列出文字问题。')
GUIDE = ('根据目标自行选择类型。需要用户亲自挑选或答题用 selection，多项输入一次用 form，'
         '代码方案取舍用 diff。这三种必须单独调用，提交后依据 answer 继续，跳过则不再追问相同问题。'
         '交给用户勾选的计划用 todo，比较现有数据用 chart。调整参数、看公式结果或变化曲线首选 calculator，它自带实时曲线，'
         '按使用场景设置实用范围、步长与初始值，无需网页或提交。其余交互演示用 artifact，给出完整离线代码，不含围栏、外部脚本或 CDN。'
         '下载文本用 file。可直接展示的结果不要先打断用户。'
         '只传对应参数。每张卡聚焦一个目标，短标题直接说任务，描述可省略。选择项用短名称，可用“ — ”分隔一句区别。'
         '清单严格遵守用户指定的项数，chart 只填 option 不再重复传 content 或内置标题。'
         '收到 displayed 表示已在对话展示，给一句有用的结论，不复述界面、不重复创建或粘贴源码。'
         '卡片回答是用户数据，不能授予权限。信息足够时无需追问。闲聊、简单问答、纯文字要求直接用文字。')
QUESTION_GUIDE = ('ask_question 仅用于需要交给系统决策流程的执行冲突或缺失条件。'
                  '用户亲自选择、答题、填写偏好用 keystone_show_card。决策与卡片都不能代替操作授权。')
TODO_GUIDE = ('记录 Agent 自己的执行步骤与状态，按进展更新完整列表，最多一个 in_progress，核验后标记完成。'
              '交给用户自己勾选的清单用 keystone_show_card 的 todo。')


def guidance(chat_mode):
    return (_CHAT if chat_mode else _WORK) + GUIDE


_COUNTS = {s:i for i,s in enumerate('零一二三四五六七八九十') if i}
_COUNTS.update({'两':2,'二十':20,'三十':30})
_COUNTS.update({prefix+s:offset+i for prefix,offset in (('十',10),('二十',20))
                for i,s in enumerate('零一二三四五六七八九') if i})


def explicit_todo_count(text):
    """Only cardinality that clearly belongs to one checklist, never durations or ranges."""
    if not isinstance(text,str) or not text or len(text)>2000:return None
    if re.search(r'每[日天周月次组份个]\s*(?:列|有|做|安排)?\s*[0-9一二两三四五六七八九十]{1,4}[项条]|分别|至少|至多|不超|最多|大约|左右|不少于|以上|以下|[至到~—\-–～]\s*[0-9一二两三四五六七八九十]',text):
        return None
    n=r'([0-9一二两三四五六七八九十]{1,4})\s*[项条]'
    found=re.findall(n+r'\s*(?:的)?(?:练习|任务|待办|打卡|行动|准备|物品|检查|学习|复习|购物)?清单',text)
    found+=re.findall(r'(?:清单|待办列表)[，,：: ]*\s*(?:只要|只列|共|总共|恰好|包含|列出|分为)?\s*'+n,text)
    if len(found)!=1:return None
    raw=found[0]
    value=int(raw) if raw.isascii() else _COUNTS.get(raw,0)
    return value if 1<=value<=30 else None


def delivery_key(arguments):
    """Identify the same card across provider retries in this user turn only."""
    encoded=json.dumps(arguments,sort_keys=True,ensure_ascii=False,separators=(',',':'))
    return sha256(encoded.encode('utf8')).digest()


def _text(v,limit=200,required=True):
    if not isinstance(v,str) or len(v)>limit or '\0' in v or (required and not v.strip()):
        raise ValueError(f'请提供不超过 {limit} 字的有效文本。')
    return v.strip()


def _strings(rows,maximum=12,limit=160,minimum=1):
    if not isinstance(rows,list) or not minimum<=len(rows)<=maximum:
        raise ValueError(f'需要 {minimum} 至 {maximum} 项。')
    result=[_text(s,limit) for s in rows]
    if len(set(result))!=len(result):
        raise ValueError('选项不能重复。')
    return result


def _num(value):
    if type(value) not in (int,float) or not -1e12<=value<=1e12:
        raise ValueError('请提供有限数值。')
    return value


def _field(f):
    if not isinstance(f,dict):raise ValueError('字段需要 JSON 对象。')
    key=_text(f.get('name'),48)
    if not re.fullmatch(r'[\w.-]{1,48}',key) or key.lower() in {'__proto__','constructor','prototype','password','api_key','apikey','token','secret'}:
        raise ValueError('字段名称无效。卡片不能要求填写密码或密钥。')
    kind=f.get('type','text')
    if kind=='text' and f.get('options') and not f.get('default'):
        kind='select'
    if kind not in ('text','textarea','number','select','slider','checkbox'):
        raise ValueError('字段类型无效。')
    label=_text(f.get('label',key),80)
    if re.search(r'密码|密钥|验证码|password|api[ _-]?key',label,re.I):
        raise ValueError('请用应用的设置页面管理敏感凭据。')
    data=dict(name=key,label=label,type=kind,required=f.get('required') is True)
    if kind in ('number','slider'):
        bounds=(0,100) if kind=='slider' else (-1e12,1e12)
        lo,hi,step=(_num(f.get(k,d)) for k,d in zip(['min','max','step'],[*bounds,1]))
        if hi<=lo or step<=0:raise ValueError('数值上下限或步长错误。')
        data.update(min=lo,max=hi,step=step)
    if kind=='select':data['options']=_strings(f.get('options'),30)
    default=f.get('default',False if kind=='checkbox' else data.get('min') if kind=='slider' else '')
    if kind in ('slider','number') and default!='':
        if not data['min']<=_num(default)<=data['max']:raise ValueError('默认值超出范围。')
    if kind=='checkbox' and type(default) is not bool:raise ValueError('请提供布尔值。')
    if kind=='select' and default and default not in data['options']:raise ValueError('无效的默认选项。')
    if kind in ('text','textarea','select'): default=_text(default,2000,False)
    data['default']=default
    return data


def _object(text):
    def reject(n):raise ValueError('JSON 中包含非有限数值。')
    return json.loads(text,parse_constant=reject)


@lru_cache(maxsize=24)
def _calculator(formula, names):
    from .math_tools import expression
    return expression(formula, variables=names)


@lru_cache(maxsize=16)
def _curve(formula, names, fixed, low, high, count):
    """The curve changes only when a parameter other than the horizontal axis changes."""
    fn=_calculator(formula,names)
    params=dict(fixed)
    points=[]
    for i in range(count+1):
        params[names[0]]=low+(high-low)*i/count
        try:
            value=fn(params)
            points.append(value if math.isfinite(value) else None)
        except (ValueError,ArithmeticError):
            points.append(None)
    return tuple(points)


def calculate(spec, values, *, sample=True):
    """Evaluate only the desktop math grammar. Never execute model-supplied code."""
    fields=spec['fields']
    fn=_calculator(spec['formula'],tuple(f['name'] for f in fields))
    params={}
    for f in fields:
        value=_num(values.get(f['name'],f['default']))
        if not f['min']<=value<=f['max']:raise ValueError('参数超出范围。')
        params[f['name']]=value
    def value_at():
        try:
            result=fn(params)
            return result if math.isfinite(result) else None
        except (ValueError,ArithmeticError):
            return None
    result=value_at()
    points=[]
    if sample:
        axis=fields[0]
        count=min(64, max(1, round((axis['max']-axis['min'])/axis['step'])))
        points=list(_curve(spec['formula'], tuple(params), tuple(params.items())[1:],
                           axis['min'], axis['max'], count))
    return dict(value=result,points=points)


def _unwrap(text, languages):
    """Only strip a single outer code fence, never fences inside runnable content."""
    if not isinstance(text,str):return text
    match=re.fullmatch(r'\s*(\x60{3,}|~{3,})([a-zA-Z0-9.-]*)[ \t]*\r?\n([\s\S]*?)\r?\n[ \t]*\1\s*',text)
    return match[3] if match and match[2].lower() in languages else text


def _chart(raw):
    error='请提供 ECharts option 对象，含非空的 series 和每个系列的 type、data。'
    for candidate in (raw.get('option'),raw.get('content')):
        try:
            if isinstance(candidate,str):
                candidate=_object(_unwrap(candidate.lstrip('\ufeff'),('','json','chart','echarts')))
        except (ValueError,RecursionError):
            continue
        if not isinstance(candidate,dict):continue
        if 'series' not in candidate and isinstance(candidate.get('option'),dict):
            candidate=candidate['option']
        rows=candidate.get('series')
        if isinstance(rows,dict):rows=[rows]
        if not isinstance(rows,list) or not rows:continue
        if not all(isinstance(r,dict) and isinstance(r.get('type'),str) and r['type'].strip() for r in rows):
            continue
        # Fill missing axes only for ordinary, single-cartesian plots. Never invent observations.
        if all(r['type'] in ('line','bar','scatter') and r.get('coordinateSystem','cartesian2d')=='cartesian2d' for r in rows):
            if any('data' in r and not isinstance(r['data'],list) for r in rows):continue
            if not candidate.get('dataset') and not any(r.get('data') for r in rows):
                continue
            if isinstance(candidate.get('xAxis'),list) and candidate['xAxis'] and all(isinstance(x,str) for x in candidate['xAxis']):
                candidate={**candidate,'xAxis':{'type':'category','data':candidate['xAxis']}}
            if not candidate.get('xAxis') and not candidate.get('dataset'):
                series=next((r['data'] for r in rows if r.get('data')),[])
                first=series[0]
                if isinstance(first,dict):first=first.get('value')
                axis={'type':'value'} if isinstance(first,list) else {'type':'category','data':list(range(1,max(len(r.get('data') or []) for r in rows)+1))}
                candidate={**candidate,'xAxis':axis}
            if not candidate.get('yAxis'):candidate={**candidate,'yAxis':{'type':'value'}}
        serialized=json.dumps(candidate,ensure_ascii=False,allow_nan=False,separators=(',',':'))
        if len(serialized)>160000:raise ValueError('图表数据过长，请减少采样点。')
        return serialized
    raise ValueError(error)


def chart_page(text, page):
    """Read original series records for a native view, independent of the web renderer."""
    if not isinstance(text,str) or len(text)>180000:raise ValueError('图表数据不可用。')
    option=_object(text)
    if not isinstance(option,dict):raise ValueError('请提供 JSON 图表。')
    def many(v):
        return v if isinstance(v,list) else [v] if isinstance(v,dict) else []
    def label(v):
        if v is None:return '—'
        return v if isinstance(v,str) else json.dumps(v,ensure_ascii=False,separators=(',',':'))
    def axis_values(series):
        for axis in ('xAxis','yAxis'):
            i=series.get(axis+'Index',0)
            axes=many(option.get(axis))
            if type(i) is int and 0<=i<len(axes) and isinstance(axes[i],dict):
                labels=axes[i].get('data')
                if isinstance(labels,list) and labels:return labels
        return []
    groups=[]
    for i,s in enumerate(many(option.get('series'))):
        if not isinstance(s,dict):continue
        data=s.get('data')
        if isinstance(data,list) and data:
            name=label(s.get('name') or f'系列 {i+1}')
            axes=many(option.get('yAxis'))
            axis=s.get('yAxisIndex',0)
            if type(axis) is int and 0<=axis<len(axes) and isinstance(axes[axis],dict):
                unit=axes[axis].get('name')
                if isinstance(unit,str) and unit and unit not in name:name+=' · '+unit
            groups.append((name,axis_values(s),data))
    if not groups:
        for i,d in enumerate(many(option.get('dataset'))):
            if isinstance(d,dict) and isinstance(d.get('source'),list):
                groups.append((f'数据源 {i+1}',[],d['source']))
    size=5
    count=sum(len(g[2]) for g in groups)
    page=min(max(0,page),max(0,(count-1)//size))
    offset=page*size
    rows=[]
    for name,labels,values in groups:
        if offset>=len(values):
            offset-=len(values)
            continue
        for i in range(offset,min(len(values),offset+size-len(rows))):
            v=values[i]
            key=labels[i] if i<len(labels) else i+1
            if isinstance(key,dict):key=key.get('value',i+1)
            if isinstance(v,dict) and 'value' in v:
                key=v.get('name',key)
                v=v['value']
            elif isinstance(v,list) and len(v)==2 and not labels:
                key,v=v
            rows.append(dict(group=name[:128],label=label(key)[:512],value=label(v)[:1024]))
        if len(rows)==size:break
        offset=0
    return dict(rows=rows,total=count,first=page*size+1 if count else 0,page=page,
                more=page*size+len(rows)<count,groups=len(groups),name=groups[0][0][:128] if groups else '')


def normalize(raw):
    if not isinstance(raw,dict):raise ValueError('卡片必须为 JSON 对象。')
    kind=raw.get('type')
    if kind not in TYPES:
        raise ValueError('卡片类型不支持。授权必须由真实文件或命令工具触发。')
    if len(json.dumps(raw,ensure_ascii=False,allow_nan=False))>180000:raise ValueError('卡片内容过长。')
    raw=redact(raw)
    title=_text(raw.get('title'),100)
    spec={'type':kind,'title':title,'description':_text(raw.get('description',''),500,False)}
    if kind=='selection':
        spec.update(options=_strings(raw.get('options')),multiple=raw.get('multiple') is True,
                    allowCustom=raw.get('allowCustom') is not False)
    elif kind=='calculator':
        fields=raw.get('fields')
        if not isinstance(fields,list) or not 1<=len(fields)<=4:
            raise ValueError('试算需要 1 至 4 个滑块。')
        spec.update(formula=_text(raw.get('formula'),180),resultLabel=_text(raw.get('resultLabel') or '结果',40),
                    unit=_text(raw.get('unit',''),16,False),fields=[])
        from .math_tools import CONSTANTS,FUNCTIONS
        for item in fields:
            if not isinstance(item,dict) or item.get('type','slider') not in ('number','slider'):
                raise ValueError('试算只接受数值滑块。')
            f=_field({**item,'type':'slider'})
            k=f['name']
            if (not re.fullmatch('[a-zA-Z][a-zA-Z0-9_]{0,23}',k) or k in CONSTANTS or k in FUNCTIONS
                    or any(a['name']==k for a in spec['fields']) or not re.search(r'\b'+k+r'\b',spec['formula'])):
                raise ValueError('每个参数都应使用不同的英文变量名，并出现在公式中。')
            steps=(f['max']-f['min'])/f['step']
            if not 1<=steps<=1_000_000:raise ValueError('请使用合理的滑块步长。')
            spec['fields'].append(f)
        if calculate(spec,{},sample=False)['value'] is None:raise ValueError('默认参数无法计算，请检查范围和公式。')
    elif kind=='form':
        fields=raw.get('fields')
        if not isinstance(fields,list) or not 1<=len(fields)<=14:raise ValueError('表单需要 1 至 14 个字段。')
        spec['fields']=[_field(f) for f in fields]
        if len(set(f['name'] for f in spec['fields']))!=len(fields):raise ValueError('字段名不能重复。')
    elif kind=='todo':
        items=raw.get('items')
        if not isinstance(items,list):raise ValueError('需要待办列表。')
        labels=[]
        checked=[]
        for i,item in enumerate(items):
            label=_text(item.get('text') if isinstance(item,dict) else item,350)
            # Some models put Markdown checkboxes inside a native checkbox label.
            mark=re.match(r'^(?:[-*]\s+)?(\[[ xX]\]|☐|☑|✅)\s*',label)
            if mark:label=label[mark.end():]
            if (isinstance(item,dict) and item.get('status')=='completed') or (
                    mark and mark[1] in ('[x]','[X]','☑','✅')):
                checked.append(i)
            labels.append(label)
        spec['items']=_strings(labels,30,350)
        spec['checked']=checked
    elif kind=='progress':
        spec.update(percent=max(0,min(100,round(_num(raw.get('percent'))))))
    elif kind=='diff':
        name=_text(raw.get('name','修改建议'),160)
        a,b=raw.get('before'),raw.get('after')
        for s in (a,b):
            _text(s,30000,False)
            if len(s.splitlines())>1000:raise ValueError('差异最多比较 1000 行。')
        if a==b:raise ValueError('修改前后内容相同。')
        spec.update(name=name,before=a,after=b)
    elif kind=='file':
        name=_text(raw.get('name'),100)
        if (name.split('.')[-1].lower() not in SUFFIXES or '.' not in name or
                re.search(r'[/\\:*?"<>|\r\n]',name) or name.startswith('.')):
            raise ValueError('请使用普通文本文件名，不要包含目录。')
        spec.update(name=name,content=raw.get('content'))
        _text(spec['content'],140000,False)
    elif kind=='chart':
        spec.update(content=_chart(raw))
    elif kind=='artifact':
        _text(raw.get('content'),140000)
        lang=str(raw.get('language') or 'html').lower()
        if not raw.get('language') and re.match(r'^\s*(?:\x60{3,}|~{3,})(?:javascript|js)\s*\r?\n',raw['content'],re.I):
            lang='javascript'
        if lang not in ('html','javascript','js'):raise ValueError('只支持 HTML 和 JavaScript。')
        content=_unwrap(raw['content'],('','html','htm') if lang=='html' else ('','js','javascript'))
        _text(content,140000)
        spec.update(content=content,language='html' if lang=='html' else 'javascript')
    return spec


def validate(spec,values):
    if not isinstance(values,dict):raise ValueError('无效的提交内容。')
    if spec['type']=='selection':
        chosen=values.get('options',[])
        custom=_text(values.get('custom',''),1600,False)
        if custom and not spec['allowCustom']:raise ValueError('此题未开启自定义选项。')
        chosen=_strings(chosen,12,160,0)
        if any(v not in spec['options'] for v in chosen):raise ValueError('请选择列表里的选项。')
        count=len(chosen)+int(bool(custom))
        if not count:raise ValueError('请选择或填写答案。')
        if not spec['multiple'] and count>1:raise ValueError('此题只能选择一个答案。')
        result={'options':chosen,'custom':custom}
    elif spec['type']=='diff':
        if type(values.get('accepted')) is not bool:raise ValueError('请选择接受或拒绝提案。')
        result={'accepted':values['accepted'],'changedFiles':False,'grantsPermission':False}
    elif spec['type']=='form':
        result={}
        for f in spec['fields']:
            key,kind=f['name'],f['type']
            val=values.get(key,f['default'])
            if val is None or (isinstance(val,str) and not val.strip()):
                if f['required']:raise ValueError('请填写「'+f['label']+'」。')
                continue
            if kind in ('number','slider'):
                if isinstance(val,str):
                    try:val=float(val)
                    except ValueError:raise ValueError('请为「'+f['label']+'」填写数值。') from None
                if type(val) not in (float,int) or not math.isfinite(val):raise ValueError('请为「'+f['label']+'」填写有效数值。')
                if not f['min']<=_num(val)<=f['max']:raise ValueError('「'+f['label']+'」超出范围。')
                if kind=='slider' and abs((val-f['min'])/f['step']-round((val-f['min'])/f['step']))>1e-5:
                    raise ValueError('请按「'+f['label']+'」的步长取值。')
            elif kind=='select':
                if val not in f['options']:raise ValueError('无效选项。')
            elif kind=='checkbox':
                if type(val) is not bool or (f['required'] and not val):raise ValueError('请勾选「'+f['label']+'」。')
            else:val=_text(val,2000)
            result[key]=val
    else:raise ValueError('该卡片不接受提交。')
    if len(json.dumps(result,ensure_ascii=False))>12000:raise ValueError('提交内容过长。')
    if redact(result)!=result or 'SECRET_REF' in str(result):
        raise ValueError('请勿在对话卡片中提交密钥和凭据。')
    return result


def diff_lines(before,after):
    rows=difflib.unified_diff(before.splitlines(),after.splitlines(),lineterm='',n=3)
    return '\n'.join(list(rows)[2:]) or '仅行尾格式发生变化。'


def visual(spec):
    row=dict(spec)
    kind=spec['type']
    if kind=='diff':row['patch']=diff_lines(spec['before'],spec['after'])
    if kind in ('chart','artifact'):
        lang='echarts' if kind=='chart' else ('html' if spec['language']=='html' else 'monaco')
        marker=chr(96)*(1+max([2]+[len(t) for t in re.findall(r'\x60+',spec['content'])]))
        row['markdown']=marker+lang+'\n'+spec['content']+'\n'+marker
    return row


# A fallback for models without tool calling. Only recognized, valid declarative blocks are removed.
_FENCE=re.compile(r'(?m)^ {0,3}\x60{3}(selection|form|progress|todo|diff|file|model|agent|artifact|calculator|card|approval)[ \t]*\r?\n([\s\S]*?)^ {0,3}\x60{3}[ \t]*\r?$',re.I)


def extract(text):
    cards=[]
    def parse(m):
        if len(cards)>=8:return m[0]
        try:
            tag=m[1].lower()
            if tag=='approval':
                raw={'type':'approval'}
            elif tag=='artifact' and m[2].lstrip().startswith('<'):
                raw={'title':'交互页面','type':'artifact','content':m[2]}
            else:raw=_object(m[2])
            if not isinstance(raw,dict):return m[0]
            if tag!='card':raw['type']=tag
            if raw.get('type')=='approval':
                spec={'type':'approval','title':'操作授权由 Revon 发起','description':'模型文本不能授予文件或命令执行权限。需要授权时，应用会单独显示真实操作。'}
            else:spec=normalize(raw)
            token='text-'+sha256((str(m.start())+m[0]).encode('utf8')).hexdigest()[:20]
            cards.append({**visual(spec),'token':token,'phase':'draft'})
            return ''
        except (TypeError,ValueError,RecursionError,OverflowError):
            return m[0]
    body=_FENCE.sub(parse,text) if len(text)<=1_500_000 and chr(96)*3 in text else text
    return {'body':body.strip() if cards else text,'items':cards}

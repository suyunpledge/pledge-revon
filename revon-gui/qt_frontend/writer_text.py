"""Offline writing diagnostics. Edits always use the original, unnormalised text."""
from __future__ import annotations

from collections import Counter
import re

WORDS = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\U00020000-\U0003134F]|[A-Za-zÀ-ɏ0-9]+(?:[-'’.][A-Za-zÀ-ɏ0-9]+)*|[^\W\d_\u3400-\u9fff]+")
HEAD = re.compile(r'^\s{0,3}(?:#{1,6}\s+\S|第[〇零一二三四五六七八九十百千万两\d]+[卷部篇章节回幕场](?:\s|[：:、·—]|$)|[一二三四五六七八九十百]+、|(?:序章|楔子|尾声|后记|前言|结语|引言)(?:$|[\s：]))')
CODE = re.compile(r'^\s*('+chr(96)+r'{3,}|~{3,})')
SKIP = re.compile(r'https?://\S+|'+chr(96)+r'[^'+chr(96)+r'\n]*'+chr(96)+r'|\[[^\]\n]{0,200}\]\([^)\n]+\)|「[^」\n]+」|“[^”\n]+”')
SENTENCE = re.compile(r'[^。！？!?；;\n]+(?:[。！？!?；;]+|$)')
RULES = [
    ('重复用字', re.compile(r'(的|了|是|在|将|与|及|也|把|对|由|并)\1(?!(?:\1))'), '核对是否误按了两次。', True),
    ('重复标点', re.compile(r'([，。；：、])\1+'), '若无特殊语气，可保留一个标点。', True),
    ('叠用词语', re.compile(r'(\b(?:the|and|of|to|is)\b)\s+\1\b',re.I), '检查是否需要重复。', True),
    ('赘词', re.compile(r'进行一个|基本上来说|从某种意义上来说|众所周知[，,]?|不得不说的是|毋庸置疑的是|总的来说[，,]?'), '试读删去这段后的句子，确认语气和限定条件仍然成立。', False),
    ('抽象表达', re.compile(r'全面赋能|深度赋能|全方位赋能|打造闭环|持续发力|具有里程碑意义|极大地提升了'), '能否说清是谁做了什么、产生了什么变化？材料不足时保留原有分寸。', False),
    ('出处待核', re.compile(r'据(?:有关|相关)?(?:权威)?(?:专家|研究|调查|数据显示|统计)|有研究(?:显示|表明)|相关数据显示'), '核对来源、时间和适用范围。已有引注可忽略。', False),
    ('待补内容', re.compile(r'(?<!\w)(?:TODO|TBD|FIXME)(?!\w)|待补充|待核实|此处插入|【待填[^】]*】'), '交付前处理占位文字。', False),
]
NUMBER = re.compile(r'(?<!\d)[+-]?\d+(?:[.,]\d+)*(?:%|％|万|亿|年|月|日|元|倍|人|公里|千克)?')
QUALIFIER = re.compile(r'可能|预计|计划|尚未|未能|无法|不再|不超过|至少|至多|仅限|据称|有望|初步|禁止|必须|不得|不一定|暂不|已经|并非|并不|未曾|不能|从未')
QUOTES = re.compile(r'“[^”\n]{1,300}”|「[^」\n]{1,300}」|《[^》\n]{1,160}》|\[\d+(?:,\s*\d+)*\]')


def utf16(s):
    return len(s.encode('utf-16-le'))//2


def offsets(s, start, end):
    """Qt indexes UTF-16 units. Reject stale or split-surrogate selections."""
    b=s.encode('utf-16-le')
    if type(start) is not int or type(end) is not int or not 0<=start<=end<=len(b)//2:
        raise ValueError('选区已变化，请重新选择。')
    try:
        return len(b[:start*2].decode('utf-16-le')),len(b[:end*2].decode('utf-16-le'))
    except UnicodeError:
        raise ValueError('选区包含不完整的字符，请重新选择。') from None


def count(s):
    return sum(1 for _ in WORDS.finditer(s))


def threads(notes):
    active=[]
    closed=0
    for raw in notes.splitlines():
        line=raw.strip().lstrip('-* ').strip()
        if re.match(r'^(\[(?: |x|X)\]|伏笔|【伏笔】|待回收|未回收|已回收)',line):
            if re.search(r'^\[[xX]\]|已回收|已解决|已完成',line):
                closed+=1
            else:
                active.append(line[:180])
    return active,closed


def inspect(text, goal=0, notes=''):
    """Line/range reports, with explicit fixes only for unambiguous local replacements."""
    issues=[]
    headings=[]
    seen={}
    nwords=paragraphs=sentences=pos=qtpos=0
    fence=''
    for line_no,raw in enumerate(text.splitlines(keepends=True),1):
        line=raw.rstrip('\r\n')
        marker=CODE.match(line)
        inside=bool(fence)
        if marker:
            if not fence:
                fence=marker[1]
            elif marker[1].startswith(fence):
                fence=''
        base=qtpos
        qtpos+=utf16(raw)
        pos+=len(raw)
        if inside or marker or not line.strip():continue
        if HEAD.match(line) and len(headings)<300:
            headings.append(dict(label=line.strip().lstrip('#').strip()[:88],line=line_no,
                                 start=base,end=base+utf16(line),offset=pos-len(raw)))
        nwords+=count(line)
        paragraphs+=1
        sentences+=len(SENTENCE.findall(line))
        if len(issues)>=60:continue
        protected=[m.span() for m in SKIP.finditer(line)]
        def report(rule,lo,hi,reason,fix=''):
            if len(issues)>=60:return
            original=line[lo:hi]
            a=base+utf16(line[:lo])
            issues.append(dict(rule=rule,line=line_no,start=a,end=a+utf16(original),
                               quote=original[:60],reason=reason,fix=fix))
        for title,pattern,tip,mechanical in RULES:
            for m in pattern.finditer(line):
                if len(issues)>=60:break
                if any(a<m.end() and m.start()<b for a,b in protected):continue
                report(title,m.start(),m.end(),tip,m[1] if mechanical else '')
        if len(issues)>=60:continue
        for m in SENTENCE.finditer(line):
            if len(issues)>=60:break
            if len(m[0])<80 or count(m[0])<80:continue
            if any(a<=m.start() and b>=m.end() for a,b in protected):continue
            report('长句',m.start(),m.end(),'本句超过 80 字。可在转折或因果处拆分，保留必要限定。')
        key=line.strip()
        if len(key)>=16 and key in seen:
            report('重复段落',0,len(line),f'与第 {seen[key]} 行相同，请确认是否有意重复。')
        elif len(key)>=16:seen[key]=line_no
    issues.sort(key=lambda r:r['start'])
    active,closed=threads(notes)
    return dict(words=nwords,paragraphs=paragraphs,sentences=sentences,characters=len(text),
                goal=goal,delta=nwords-goal if goal else 0,headings=headings,issues=issues,
                openThreads=len(active),closedThreads=closed,threads=active[:12])


def changes(before,after,locked=''):
    """Report evidence changes for the author to judge, without claiming to fact-check."""
    reports=[]
    if not before:return reports
    for label,rule in [('数字或单位',NUMBER),('语气与限定',QUALIFIER),('引文、书名或引注',QUOTES)]:
        old=Counter(rule.findall(before))
        new=Counter(rule.findall(after))
        if old==new:continue
        diff=[]
        for sign,values in [('原有',old-new),('新增',new-old)]:
            if values:diff.append(sign+' '+'、'.join(x[:36] for x in list(values)[:6]))
        reports.append(label+'有变化　'+'　'.join(diff))
    missing=[s.strip() for s in re.split(r'[、，,\n]',locked) if s.strip() and s.strip() in before and s.strip() not in after]
    if missing:reports.append('保留词缺失　'+'、'.join(missing[:8]))
    return reports


def select_notes(notes, query, limit=1600):
    """Prioritise explicit terms, names already in the passage and unresolved plot threads."""
    active,_=threads(notes)
    priorities=set(active)
    ranks=[]
    for i,line in enumerate(notes.splitlines()):
        line=line.strip()
        if not line:continue
        keys=re.split(r'[\s【】\[\]|｜:：,，、；]+',line)[:6]
        score=3*int(line[:180] in priorities)+sum(6 for s in keys if len(s)>1 and s in query)
        if re.match(r'^\[[xX]\]|^已回收',line):score-=4
        ranks.append((-score,i,line[:380]))
    out=[]
    for score,_,line in sorted(ranks):
        if limit<=0:break
        if score>0:continue
        out.append(line[:limit])
        limit-=len(line)+1
    return '\n'.join(out)

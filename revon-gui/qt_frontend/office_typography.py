"""Validated paragraph typography shared by DOCX import/export and the editor."""
import re

FAMILIES = {
    'yahei': ('微软雅黑', 'microsoft yahei', 'microsoft yahei ui'),
    'song': ('宋体', 'simsun'),
    'hei': ('黑体', 'simhei'),
    'kai': ('楷体', 'kaiti'),
    'arial': ('Arial',),
    'times': ('Times New Roman',),
    'calibri': ('Calibri',),
    'consolas': ('Consolas',),
}
FACE = {name.casefold():code for code,names in FAMILIES.items() for name in names}
ALIGNS = {'center','right','left','both'}
SIMPLE = ALIGNS | {'bold','italic','underline'}


def validate_format(value):
    flags = value.split()
    unique = set(flags)
    fonts = [f for f in flags if f.startswith('font-') and f[5:] in FAMILIES]
    sizes = [f for f in flags if re.fullmatch(r'hp-[1-9]\d{1,2}',f) and 16 <= int(f[3:]) <= 144]
    if (len(value)>72 or not unique <= SIMPLE | set(fonts) | set(sizes) or len(flags)!=len(unique)
            or len(unique & ALIGNS)>1 or len(fonts)>1 or len(sizes)>1):
        raise ValueError("文档段落格式无效。")


def read_type(runs):
    """Only copy direct styling if uniform, retaining text when styles differ."""
    fonts, sizes = set(), set()
    for run in runs:
        font = run.find('{*}rPr/{*}rFonts')
        attrs = {k.rsplit('}',1)[-1]:v for k,v in font.attrib.items()} if font is not None else {}
        fonts.add(FACE.get((attrs.get('eastAsia') or attrs.get('ascii','')).casefold()))
        sz = run.find('{*}rPr/{*}sz')
        raw = next((v for k,v in sz.attrib.items() if k.endswith('}val')), '') if sz is not None else ''
        sizes.add(raw if re.fullmatch(r'[1-9]\d{1,2}',raw) and 16<=int(raw)<=144 else None)
    if len(fonts)==1 and None not in fonts:
        yield 'font-'+fonts.pop()
    if len(sizes)==1 and None not in sizes:
        yield 'hp-'+sizes.pop()


def write_type(run, flags):
    from docx.oxml.ns import qn
    from docx.shared import Pt
    for flag in flags:
        if flag.startswith('font-'):
            family = FAMILIES[flag[5:]][0]
            run.font.name = family
            run._element.get_or_add_rPr().rFonts.set(qn('w:eastAsia'),family)
        elif flag.startswith('hp-'):
            run.font.size = Pt(int(flag[3:])/2)

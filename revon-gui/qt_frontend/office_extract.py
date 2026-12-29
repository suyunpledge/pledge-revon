"""Ordered, text-first extraction shared by the editor and local conversation attachments."""
from dataclasses import dataclass
import csv
import posixpath
import re
from pathlib import Path

from .input_source import (
    WORD, SHEET, DECK, LEGACY, MiB, check_cancel, package, pdf_document, text_stream,
)


@dataclass(frozen=True)
class Block:
    text: str
    style: str = 'paragraph'
    location: str = ''
    chart: bytes | None = None
    formatting: str = ''


LABEL = {'table': '表格', 'heading': '标题', 'bullet': '列表', 'numbered': '编号列表', 'quote': '引用',
         'header': '页眉', 'footer': '页脚', 'note': '注释', 'image': '图像说明'}


def _local(node):
    return node.tag.rsplit('}', 1)[-1] if isinstance(node.tag, str) else ''


def _attr(node, key, default=''):
    if node is not None:
        for name, value in node.attrib.items():
            if name.rsplit('}', 1)[-1] == key:
                return value
    return default


def _relationships(book, part):
    folder, filename = posixpath.split(part)
    rels = posixpath.join(folder, '_rels', filename + '.rels')
    if rels not in book.names:
        return {}
    result = {}
    for item in book.xml(rels):
        raw = item.get('Target', '')
        if (item.get('TargetMode', '').casefold() == 'external' or not raw or
                ':' in raw or '\\' in raw or raw.startswith('//')):
            continue
        name = posixpath.normpath(posixpath.join(folder, raw)).lstrip('/')
        if name in book.names and not name.startswith('../'):
            result[item.get('Id')] = (item.get('Type', '').rsplit('/', 1)[-1], name)
    return result


def _ref(node):
    return next((value for key, value in node.attrib.items()
                 if key.endswith('}id') and 'relationships' in key), '')


def _word_styles(book):
    aliases = {}
    if 'word/styles.xml' in book.names:
        for s in book.xml('word/styles.xml').iter('{*}style'):
            aliases[_attr(s, 'styleId')] = _attr(s.find('{*}name'), 'val')
    numbers = {}
    if 'word/numbering.xml' in book.names:
        root = book.xml('word/numbering.xml')
        kinds = {_attr(s, 'abstractNumId'): _attr(s.find('.//{*}numFmt'), 'val') for s in root.iter('{*}abstractNum')}
        for num in root.iter('{*}num'):
            ident = _attr(num.find('{*}abstractNumId'), 'val')
            numbers[_attr(num, 'numId')] = kinds.get(ident)
    return aliases, numbers


def _word_format(para):
    # Paragraph-level editor: retain uniform direct formatting, never promote
    # a single bold word or a hyperlink to the style of the entire paragraph.
    runs = [run for run in para.iter('{*}r') if run.find('{*}t') is not None and _visible(run, para)]
    flags = []
    for short, long in (('b', 'bold'), ('i', 'italic'), ('u', 'underline')):
        if runs and all((prop := r.find('{*}rPr/{*}' + short)) is not None and
                        _attr(prop, 'val', '1') not in {'0','false','off','none'} for r in runs):
            flags.append(long)
    align = _attr(para.find('{*}pPr/{*}jc'), 'val')
    if align in ('left','center','right','both'):
        flags.append(align)
    from .office_typography import read_type
    flags.extend(read_type(runs))
    return ' '.join(flags)


def _word_style(para, aliases, numbers):
    prop = para.find('{*}pPr')
    if prop is not None:
        ident = _attr(prop.find('{*}pStyle'), 'val')
        name = (ident + ' ' + aliases.get(ident, '')).strip().lower()
        if name.startswith(('heading', '标题', 'title')) or re.search(r'\b(heading|title)\b|标题', name):
            return 'heading'
        if 'list bullet' in name or 'listbullet' in name:
            return 'bullet'
        if 'list number' in name or 'listnumber' in name:
            return 'numbered'
        if 'quote' in name or '引用' in name:
            return 'quote'
        if 'caption' in name or '题注' in name:
            return 'note'
        num = _attr(prop.find('{*}numPr/{*}numId'), 'val')
        if num and num != '0':
            return 'bullet' if numbers.get(num) == 'bullet' else 'numbered'
    return 'paragraph'


def _visible(item, root):
    for p in item.iterancestors():
        if p is root:
            break
        if _local(p) in {'del', 'moveFrom', 'fallback', 'Fallback'}:
            return False
        if _local(p) == 'r' and p.find('{*}rPr/{*}vanish') is not None:
            return False
    return True


def _paragraph(para):
    """Run order includes hyperlinks and content controls, excluding deleted text and field instructions."""
    pieces = []
    for node in para.iter('{*}t', '{*}tab', '{*}br', '{*}cr', '{*}noBreakHyphen', '{*}docPr', '{*}footnoteReference'):
        if not _visible(node, para):
            continue
        kind = _local(node)
        if kind == 't':
            pieces.append(node.text or '')
        elif kind == 'docPr':
            alt = node.get('descr') or node.get('title')
            pieces.append('[图片：' + alt[:320] + ']' if alt else '[图片]')
        elif kind == 'footnoteReference':
            pieces.append('[' + _attr(node, 'id') + ']')
        elif kind == 'noBreakHyphen':
            pieces.append('‑')
        else:
            pieces.append('\t' if kind == 'tab' else '\n')
    return ''.join(pieces)


def _cell(s):
    return s.replace('\t', ' ').replace('\n', ' / ').replace('\r', '')


def _word_row(row):
    values = []
    for cell in row.iter('{*}tc'):
        if next(cell.iterancestors('{*}tr'), None) is not row:
            continue
        content = (_paragraph(p) for p in cell.iter('{*}p'))
        values.append(_cell(' / '.join(filter(None, content))))
        span = _attr(cell.find('{*}tcPr/{*}gridSpan'), 'val', '1')
        if len(span) <= 3 and span.isdecimal() and 1 < int(span) <= 64:
            values.extend([''] * (int(span) - 1))
    return '\t'.join(values)


def _word(book):
    part = 'word/document.xml'
    rels = _relationships(book, part)
    aliases, numbers = _word_styles(book)
    seen = set()

    def ancillary(kind):
        for typ, path in rels.values():
            if typ != kind or path in seen or not path.startswith('word/'):
                continue
            seen.add(path)
            for node in book.iterxml(path, ('{*}p',), nested=('p',)):
                text = _paragraph(node)
                if not text.strip():
                    continue
                side = kind if kind in ('header', 'footer') else 'note'
                label = {'footnotes': '脚注', 'endnotes': '尾注', 'comments': '批注'}.get(kind, '')
                if label:
                    ref = _attr(node.getparent(), 'id')
                    text = f'{label} {ref}  {text}'
                yield Block(text, side)
    yield from ancillary('header')
    # Consume rows as they close. Retaining the whole XML subtree for a long
    # Word table would defeat the streaming limit even for very short cell text.
    group, length, table_index, body = [], 0, 1, False
    tags = ('{*}p', '{*}tr', '{*}tbl', '{*}body')
    for node in book.iterxml(part, tags, nested=('p', 'tr', 'del', 'moveFrom', 'Fallback')):
        tag = _local(node)
        if tag == 'body':
            body = _local(node.getparent()) == 'document'
            continue
        if tag == 'tr':
            row = _word_row(node)
            if group and (length + len(row) >= 30000 or len(group) >= 128):
                yield Block('\n'.join(group), 'table', f'表格 {table_index}')
                group, length = [], 0
            group.append(row)
            length += len(row) + 1
            continue
        if tag == 'tbl':
            if group:
                yield Block('\n'.join(group), 'table', f'表格 {table_index}')
                group, length = [], 0
            table_index += 1
            continue
        chart = None
        for item in node.iter('{*}chart'):
            typ, path = rels.get(_ref(item), ('', ''))
            if typ == 'chart' and path.startswith('word/charts/'):
                chart = book.blob(path)
                break
        text = _paragraph(node)
        if chart:
            text = text.removesuffix('[图片]').removesuffix('\n')
        yield Block(text, _word_style(node, aliases, numbers), chart=chart, formatting=_word_format(node))
    if not body:
        raise ValueError('Word 文件缺少正文结构，无法导入。')
    for kind in ('footnotes', 'endnotes', 'comments', 'footer'):
        yield from ancillary(kind)


def _rich_text(node):
    return ''.join(t.text or '' for t in node.iter('{*}t') if _local(t.getparent()) != 'rPh')


def _xlsx(book):
    """Walk only populated rows, never an untrusted sheet dimension or empty rectangle."""
    strings = []
    if 'xl/sharedStrings.xml' in book.names:
        total = 0
        for node in book.iterxml('xl/sharedStrings.xml', ('{*}si',)):
            word = _rich_text(node)
            total += len(word)
            if total > 16 * MiB or len(strings) >= 400000:
                raise ValueError('共享文本表过大，请按工作表拆分后再试。')
            strings.append(word)
    part = 'xl/workbook.xml'
    links = _relationships(book, part)
    for sheet in book.xml(part).iter('{*}sheet'):
        typ, name = links.get(_ref(sheet), ('', ''))
        if typ != 'worksheet':
            continue
        title = sheet.get('name', 'Sheet')
        yield Block(title, 'heading', '工作表')
        for n, row in enumerate(book.iterxml(name, ('{*}row',)), 1):
            values = []
            for cell in row.iter('{*}c'):
                typ = cell.get('t')
                value = cell.findtext('{*}v', '')
                if typ == 's':
                    if not value.isdecimal() or int(value) >= len(strings):
                        raise ValueError('工作表中有损坏的共享字符串引用。')
                    value = strings[int(value)]
                elif typ == 'inlineStr':
                    value = _rich_text(cell)
                elif typ == 'b':
                    value = 'TRUE' if value == '1' else 'FALSE'
                formula = cell.findtext('{*}f', '')
                if formula:
                    value = '=' + formula + (' → ' + value if value else '')
                if value:
                    values.append(cell.get('r', '') + ': ' + value)
            if values:
                yield Block('\t'.join(values), location=title + ' · 第 ' + row.get('r', str(n)) + ' 行')


def chart_text(data):
    from lxml import etree as ET
    node = ET.fromstring(data, ET.XMLParser(resolve_entities=False, load_dtd=False, no_network=True))
    return ' | '.join(item.text for item in node.iter('{*}t', '{*}v', '{*}f') if item.text)


def _pptx(book):
    part = 'ppt/presentation.xml'
    links = _relationships(book, part)
    for n, page in enumerate(book.xml(part).iter('{*}sldId'), 1):
        typ, path = links.get(_ref(page), ('', ''))
        if typ != 'slide':
            raise ValueError('幻灯片引用已损坏。')
        label = f'幻灯片 {n}'
        for p in book.iterxml(path, ('{*}p', '{*}tbl'), nested=('tbl',)):
            if _local(p) == 'tbl':
                rows = ['\t'.join(_cell(_rich_text(c)) for c in row.iter('{*}tc')) for row in p.iter('{*}tr')]
                yield Block('\n'.join(rows), 'table', label)
            elif text := _rich_text(p):
                yield Block(text, location=label)
        for typ, target in _relationships(book, path).values():
            if typ == 'notesSlide':
                for p in book.iterxml(target, ('{*}p',)):
                    if any(_attr(shape.find('.//{*}ph'), 'type') in ('sldNum', 'hdr', 'ftr', 'dt') for shape in p.iterancestors('{*}sp')):
                        continue
                    if text := _rich_text(p):
                        yield Block(text, 'note', label + ' · 备注')
            elif typ == 'chart':
                yield Block(chart_text(book.blob(target)), location=label + ' · 图表')


def _odf(book, ext):
    if 'META-INF/manifest.xml' in book.names and any(
            True for _ in book.xml('META-INF/manifest.xml').iter('{*}encryption-data')):
        raise ValueError('请先解密 OpenDocument 文件。')
    if ext == '.ods':
        current = None
        row_index = 0
        budget = 0
        for row in book.iterxml('content.xml', ('{*}table-row',)):
            table = next(row.iterancestors('{*}table'), None)
            if table is None:
                continue
            if current is not table:
                current, row_index = table, 0
                yield Block(_attr(table, 'name', 'Sheet'), 'heading', '工作表')
            values = []
            pending = 0
            for cell in row:
                if _local(cell) not in ('table-cell', 'covered-table-cell'):
                    continue
                amount = int(_attr(cell, 'number-columns-repeated', '1'))
                text = ' '.join(''.join(p.itertext()) for p in cell.iter('{*}p')) or _attr(cell, 'value')
                if not text:
                    pending += amount
                    continue
                if not 1 <= amount <= 16384 or not 0 <= pending <= 16384 or len(values)+pending+amount > 16384:
                    raise ValueError('电子表格的重复列超出解析范围。')
                budget += amount * (1 + len(text))
                if budget > 24*MiB:
                    raise ValueError('电子表格的重复数据过多。')
                values.extend(['']*pending + [_cell(text)]*amount)
                pending = 0
            repeats = int(_attr(row, 'number-rows-repeated', '1'))
            if values:
                data = '\t'.join(values)
                budget += repeats * (1+len(data))
                if not 1 <= repeats <= 100000 or budget > 24*MiB:
                    raise ValueError('电子表格的重复行超出解析范围。')
                for i in range(repeats):
                    yield Block(data, location=str(row_index+i+1))
            row_index += repeats
        return
    if ext == '.odp':
        for n, page in enumerate(book.iterxml('content.xml', ('{*}page',)), 1):
            yield Block('\n'.join(''.join(p.itertext()) for p in page.iter('{*}p', '{*}h')),
                        location=f'幻灯片 {n}')
        return
    for item in book.iterxml('content.xml', ('{*}p', '{*}h', '{*}table'), nested=('table',)):
        if _local(item) == 'table':
            rows = ['\t'.join(_cell(''.join(c.itertext())) for c in row.iter('{*}table-cell'))
                    for row in item.iter('{*}table-row')]
            yield Block('\n'.join(rows), 'table')
        else:
            style = 'heading' if _local(item) == 'h' else ('bullet' if any(_local(p)=='list-item' for p in item.iterancestors()) else 'paragraph')
            yield Block(''.join(item.itertext()), style)


def blocks(stream, path, cancel=None):
    ext = Path(path).suffix.lower()
    if ext in LEGACY:
        raise ValueError(f'旧版 {ext} 请先在 Office 中另存为 {LEGACY[ext]}。')
    if ext in ('.csv', '.tsv'):
        with text_stream(stream, cancel) as text:
            try:
                rows = csv.reader(text, delimiter='\t' if ext == '.tsv' else ',')
                for i, row in enumerate(rows, 1):
                    check_cancel(cancel)
                    yield Block('\t'.join(_cell(c) for c in row), location=f'第 {i} 行')
            except csv.Error as exc:
                raise ValueError('无法读取分隔表格，请检查单元格长度及引号。') from exc
        return
    if ext == '.pdf':
        has_text = False
        with pdf_document(stream) as pdf:
            for i in range(pdf.pageCount()):
                check_cancel(cancel)
                text = pdf.getAllText(i).text().strip().replace('\r\n', '\n')
                has_text |= bool(text)
                yield Block(text or '[本页无可提取文本]', location=f'第 {i+1} 页')
        if not has_text:
            raise ValueError('PDF 没有文字层，扫描件请先进行 OCR 识别。')
        return
    if ext == '.rtf':
        from .rtf_text import paragraphs
        for text in paragraphs(stream, cancel):
            yield Block(text)
        return
    if ext in WORD | SHEET | DECK | {'.odt', '.ods', '.odp'}:
        with package(stream, cancel) as book:
            if ext in WORD:
                yield from _word(book)
            elif ext in SHEET:
                yield from _xlsx(book)
            elif ext in DECK:
                yield from _pptx(book)
            else:
                yield from _odf(book, ext)
        return
    with text_stream(stream, cancel) as source:
        while line := source.readline(256*1024):
            check_cancel(cancel)
            if '\x00' in line:
                raise ValueError('无法将二进制文件当作文本读取。')
            yield Block(line.rstrip('\r\n'))


def _mask_cells(text, scope, keys, *, excel=False):
    """Cover credential columns/key-value rows which are not assignment expressions."""
    from revon.secrets import secret_field
    result = []
    for row in text.split('\n'):
        fields = row.split('\t')
        columns = []
        labels = set()
        for i, field in enumerate(fields):
            ref = re.match(r'^([A-Z]{1,3})[0-9]{1,7}: ', field) if excel else None
            prefix = ref[0] if ref else ''
            key = ref[1] if ref else i
            value = field[len(prefix):]
            columns.append((key, value, prefix))
            label = value.strip().strip(':：')
            if 0 < len(label) <= 100 and (secret_field(label) or label in ('密码','令牌','访问密钥','私钥')):
                labels.add(key)
        for i, (key, value, prefix) in enumerate(columns):
            if (key not in labels and value and (key in keys or
                    (len(columns) == 2 and i == 1 and columns[0][0] in labels))):
                fields[i] = prefix + str(scope.reference(value))
        keys.update(labels)
        result.append('\t'.join(fields))
    return '\n'.join(result)


def document_chunks(stream, path, cancel=None, *, scope=None):
    """Semantic locations keep evidence useful even when it is paged out of the initial prompt."""
    ext = Path(path).suffix.lower()
    protected, table = set(), None
    for i, b in enumerate(blocks(stream, path, cancel), 1):
        text = b.text
        if scope:
            if b.style == 'heading':
                protected.clear()
            if b.style == 'table':
                if not b.location or b.location != table:
                    table, protected = b.location, set()
                text = _mask_cells(text, scope, protected)
            elif ext in SHEET | {'.ods','.csv','.tsv'} and b.style != 'heading':
                text = _mask_cells(text, scope, protected, excel=ext in SHEET)
        role = LABEL.get(b.style, '')
        if role and role in b.location:
            role = ''
        label = ' · '.join(filter(None, (b.location or f'段落 {i}', role)))
        yield f'【{label}】{text}\n'
        if b.chart:
            yield '【图表】' + chart_text(b.chart) + '\n'

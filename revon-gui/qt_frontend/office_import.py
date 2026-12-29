"""Convert the readable subset of a chosen source into a separate, editable Office copy."""
import csv
from pathlib import Path

from .input_source import EditorCapacity, DECK, LEGACY, SHEET, WORD, package, source, text_stream
from .office_extract import blocks

_CAPACITY = '内容超出单份可编辑副本容量，请将原文件拖入对话框分段阅读，或按章节拆分。'


class _Fields(dict):
    """Stop before constructing an oversized editor object. Import is all-or-nothing."""
    def __init__(self):
        super().__init__()
        self.cost = 0

    def __setitem__(self, key, value):
        self.cost += len(key) + len(value.encode('utf-8')) + 6
        if len(self) >= 20000 or len(value) > 32000 or self.cost > 6*1024*1024 - 1024:
            raise EditorCapacity(_CAPACITY)
        super().__setitem__(key, value)


def _cell(fields, tab, row, col, text):
    from .office_formats import col_name
    if text == '':
        return
    if not (1 <= tab <= 99 and 1 <= row <= 9999 and 1 <= col <= 702):
        raise EditorCapacity(_CAPACITY)
    prefix = f'T{tab}.' if tab > 1 else ''
    fields[prefix + col_name(col) + str(row)] = text


def _excel(file):
    from .office_chart_excel import read_excel_chart
    from .office_formats import col_name
    import openpyxl

    fields, rows, charts, helpers = _Fields(), {}, {}, set()
    book = openpyxl.load_workbook(file, read_only=True, data_only=False, keep_links=False)
    try:
        count = 0
        for i, sheet in enumerate(book, 1):
            if i > 99:
                raise EditorCapacity(_CAPACITY)
            data = rows[sheet.title] = {}
            # Stored dimensions may describe millions of empty formatted cells.
            # Read actual records only, and reject coordinates the editor cannot address.
            sheet.reset_dimensions()
            for row in sheet.iter_rows():
                for cell in row:
                    if cell.value is None:
                        continue
                    if cell.row > 9999 or cell.column > 702:
                        raise EditorCapacity(_CAPACITY)
                    count += 1
                    if count > 20000:
                        raise EditorCapacity(_CAPACITY)
                    data[col_name(cell.column) + str(cell.row)] = str(cell.value)
        for sheet in book:
            chart = read_excel_chart(book, sheet, rows)
            if chart:
                charts[sheet.title], helper = chart
                helpers.add(helper)
        for idx, name in enumerate((n for n in rows if n not in helpers), 1):
            fields[f'T{idx}.name'] = name
            if name in charts:
                fields[f'T{idx}.chart'] = charts[name]
            prefix = '' if idx == 1 else f'T{idx}.'
            for k, v in rows[name].items():
                fields[prefix + k] = v
    finally:
        book.close()
    return fields


def _document(stream, path):
    from .office_chart_ooxml import read_chart
    fields = _Fields()
    ext = path.suffix.lower()
    count = 0

    def add(text, style='paragraph'):
        nonlocal count
        count += 1
        if count > 9999:
            raise EditorCapacity(_CAPACITY)
        k = 'P' + str(count)
        fields[k] = text
        if style != 'paragraph':
            fields[k + '.style'] = style
        return k

    for block in blocks(stream, path):
        value, style = block.text, block.style
        if ext == '.pdf':
            add(block.location, 'heading')
        if ext == '.md':
            if value.startswith(('# ', '## ', '### ', '#### ')):
                value, style = value.lstrip('#').lstrip(), 'heading'
            elif value.startswith(('- ', '* ', '+ ')):
                value, style = value[2:], 'bullet'
            elif value.startswith('> '):
                value, style = value[2:], 'quote'
        if style == 'table':
            # Word rows stay tab/newline delimited in the AI-editable field. Never
            # create a giant rectangular grid as a side effect of a ragged table.
            rows = value.split('\n')
            width = max(r.count('\t')+1 for r in rows)
            if width > 64 or len(rows)*width > 4096 or len(value) > 32000:
                raise EditorCapacity(_CAPACITY)
        while len(value) > 32000:
            split = max(value.rfind('\n', 16000, 32000), value.rfind(' ', 16000, 32000))
            split = split + 1 if split > 0 else 32000
            add(value[:split], style)
            value = value[split:]
        key = add(value, style)
        if block.formatting:
            fields[key + '.format'] = block.formatting
        if block.chart and (embedded := read_chart(block.chart)):
            fields[key + '.chart'] = embedded
    return fields


def import_file(path):
    path = Path(path)
    ext = path.suffix.lower()
    with source(path) as stream:
        if ext in SHEET | DECK:
            with package(stream) as book, book.interchange('xl' if ext in SHEET else 'ppt') as file:
                if ext in SHEET:
                    return 'spreadsheet', _excel(file)
                from .office_powerpoint import read_presentation
                return 'presentation', read_presentation(file)
        if ext in {'.csv', '.tsv'}:
            fields = _Fields()
            with text_stream(stream) as text:
                reader = csv.reader(text, delimiter='\t' if ext == '.tsv' else ',')
                for r, row in enumerate(reader, 1):
                    for c, value in enumerate(row, 1):
                        _cell(fields, 1, r, c, value)
            return 'spreadsheet', fields
        if ext == '.ods':
            fields, tab = _Fields(), 0
            for block in blocks(stream, path):
                if block.style == 'heading':
                    tab += 1
                    if tab > 99:
                        raise EditorCapacity(_CAPACITY)
                    fields[f'T{tab}.name'] = block.text
                else:
                    for c, value in enumerate(block.text.split('\t'), 1):
                        _cell(fields, tab, int(block.location), c, value)
            return 'spreadsheet', fields
        if ext == '.odp':
            fields = _Fields()
            for n, block in enumerate(blocks(stream, path), 1):
                if n > 999:
                    raise EditorCapacity(_CAPACITY)
                title, _, text = block.text.partition('\n')
                fields[f'S{n}'] = title
                fields[f'S{n}.body'] = text
            return 'presentation', fields
        if ext in WORD | {'.md', '.txt', '.rtf', '.odt', '.pdf'}:
            return 'document', _document(stream, path)
        if ext in LEGACY:
            raise ValueError(f'请将 {ext} 另存为 {LEGACY[ext]} 后导入。')
        raise ValueError('请选择 Office、OpenDocument、PDF、RTF、Markdown、TXT、CSV 或 TSV 文件。')


def export_word(fields, order):
    from docx import Document
    from .office_chart_ooxml import add_word_chart
    doc = Document()
    styles = {'heading': 'Heading 1', 'bullet': 'List Bullet', 'numbered': 'List Number',
              'quote': 'Quote', 'note': 'Caption'}
    for n in order:
        key = f'P{n}'
        text, style = fields.get(key, ''), fields.get(key+'.style', 'paragraph')
        if style == 'table':
            rows = [r.split('\t') for r in text.split('\n')]
            columns = max(map(len, rows))
            if columns > 64 or columns * len(rows) > 4096:
                raise ValueError('请将文档表格拆分至每张不超过 64 列、4096 格。')
            table = doc.add_table(rows=len(rows), cols=columns)
            table.style = 'Table Grid'
            for row, values in zip(table.rows, rows):
                for cell, value in zip(row.cells, values):
                    cell.text = value
            if key+'.chart' not in fields:
                continue
            paragraph = doc.add_paragraph()
        elif style in ('header', 'footer'):
            container = getattr(doc.sections[0], style)
            paragraph = container.paragraphs[0] if len(container.paragraphs)==1 and not container.paragraphs[0].text else container.add_paragraph()
            paragraph.text = text
        else:
            paragraph = doc.add_paragraph(text, styles.get(style, 'Normal'))
        fmt = fields.get(key + '.format', '').split()
        if fmt:
            from docx.enum.text import WD_ALIGN_PARAGRAPH
            from .office_typography import write_type
            for run in paragraph.runs:
                write_type(run, fmt)
                for prop in ('bold', 'italic', 'underline'):
                    if prop in fmt:
                        setattr(run, prop, True)
            for word, mode in (('left', WD_ALIGN_PARAGRAPH.LEFT), ('center', WD_ALIGN_PARAGRAPH.CENTER),
                               ('right', WD_ALIGN_PARAGRAPH.RIGHT), ('both', WD_ALIGN_PARAGRAPH.JUSTIFY)):
                if word in fmt:
                    paragraph.alignment = mode
        if key + '.chart' in fields:
            add_word_chart(paragraph, fields[key + '.chart'])
    return doc

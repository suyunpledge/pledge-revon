"""Read visible RTF text only. Skip destinations, links' instructions and embedded binary objects."""
from .input_source import check_cancel

_IGNORE = frozenset('fonttbl colortbl stylesheet info filetbl listtable listoverridetable xmlnstbl '
                    'themedata datastore pict object objdata shppict nonshppict fldinst generator '
                    'annotation datafield pntext colorschememapping'.split())
_SYMBOLS = {'emdash': '—', 'endash': '–', 'bullet': '•', 'lquote': '‘', 'rquote': '’',
            'ldblquote': '“', 'rdblquote': '”', 'tab': '\t', 'cell': '\t', 'line': '\n'}


def paragraphs(stream, cancel=None):
    if stream.read(5) != b'{\\rtf':
        raise ValueError('RTF 文件头无效。')
    stream.seek(0)
    stack = []
    hidden, skip, codec, fallback = False, 1, 'cp1252', 0
    out = []
    raw = bytearray()

    def flush():
        if raw:
            out.append(raw.decode(codec, errors='replace'))
            raw.clear()

    def value():
        flush()
        s = ''.join(out)
        out.clear()
        return s.encode('utf-16-le', 'surrogatepass').decode('utf-16-le', 'replace')

    def visible(data):
        nonlocal fallback
        if fallback:
            fallback -= 1
        elif not hidden:
            raw.extend(data)

    def chunks():
        while chunk := stream.read(65536):
            check_cancel(cancel)
            yield from chunk

    data = iter(chunks())
    ch = next(data, None)
    while ch is not None:
        if ch in (123, 125):
            flush()
            fallback = 0
            if ch == 123:
                if len(stack) > 128:
                    raise ValueError('RTF 嵌套层数过多。')
                stack.append((hidden, skip, codec))
            elif stack:
                hidden, skip, codec = stack.pop()
            else:
                raise ValueError('RTF 分组不完整。')
        elif ch != 92:
            if ch not in (10, 13):
                visible(bytes([ch]))
        else:
            sym = next(data, None)
            if sym is None:
                break
            if sym == 39:
                try:
                    visible(bytes([int(bytes([next(data), next(data)]), 16)]))
                except (StopIteration, ValueError):
                    raise ValueError('RTF 转义不完整。') from None
            elif not chr(sym).isascii() or not chr(sym).isalpha():
                if sym == 42:
                    hidden = True
                elif sym in (92, 123, 125, 126):
                    visible(bytes([32 if sym == 126 else sym]))
            else:
                flush()
                word = ''
                while sym is not None and sym < 128 and chr(sym).isalpha() and len(word) < 64:
                    word += chr(sym)
                    sym = next(data, None)
                negative = sym == 45
                if negative:
                    sym = next(data, None)
                num = 0
                while sym is not None and 48 <= sym <= 57:
                    num = num * 10 + sym - 48
                    if num > 2**32:
                        raise ValueError('RTF 数字参数过长。')
                    sym = next(data, None)
                if negative:
                    num = -num
                ch = next(data, None) if sym == 32 else sym
                if word == 'bin':
                    for _ in range(num):
                        if ch is None:
                            raise ValueError('RTF 二进制片段不完整。')
                        ch = next(data, None)
                elif word in _IGNORE or word in ('v', 'deleted') and num != 0:
                    hidden = True
                elif word == 'ansicpg':
                    codec = {936:'gbk', 950:'big5', 65001:'utf-8', 932:'cp932', 1252:'cp1252'}.get(num, 'cp1252')
                elif word == 'uc':
                    skip = min(32, max(0, num))
                elif not hidden:
                    if word == 'u':
                        out.append(chr(num & 65535))
                        fallback = skip
                    elif word in ('par', 'row', 'page'):
                        yield value()
                    elif word in _SYMBOLS:
                        out.append(_SYMBOLS[word])
                if len(out) > 262144:
                    yield value()
                continue
        if len(raw) >= 262144:
            yield value()
        ch = next(data, None)
    if stack:
        raise ValueError('RTF 分组未闭合。')
    if out or raw:
        yield value()

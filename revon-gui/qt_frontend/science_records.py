"""Small session-bound evidence snapshots and local citation formatting."""
import hashlib
import json
import re
from uuid import uuid4

from .store import SessionStore


_REF = re.compile(r'R([0-9a-f]{16})-([1-8])')
UNIVERSE_REF = re.compile(r'U([0-9a-f]{16})')
PAGE_SIZE = 2400


class Evidence:
    def __init__(self, folder, session):
        # No model-supplied paths, no shared/global reference counter.
        scope = hashlib.sha256(session.encode('utf-8')).hexdigest()[:32]
        self.directory = folder / 'science-records' / scope
        self.root = folder.resolve()

    def _path(self, batch):
        if self.directory.resolve() != self.root / 'science-records' / self.directory.name:
            raise ValueError('证据缓存目录不可用。')
        path = self.directory / (batch + '.json')
        if path.is_symlink():
            raise ValueError('证据文件不可用。')
        return path

    def save(self, result):
        """Keep source data outside model context. Return a compact, addressable manifest."""
        batch = uuid4().hex[:16]
        if result['records']:
            SessionStore.atomic(self._path(batch), result)
        compact = []
        for number, item in enumerate(result['records'], 1):
            summary = {k: item[k] for k in ('title', 'year', 'venue', 'kind', 'doi', 'url', 'sources',
                                           'retracted', 'update_notice', 'alternatives', 'license', 'version')
                       if k in item and item[k] != ''}
            summary.update(ref=f'R{batch}-{number}', first_author=next(iter(item['authors']), ''),
                           has_abstract=bool(item.get('abstract')))
            compact.append(summary)
        return {**result, 'records': compact}

    def read(self, ref):
        match = _REF.fullmatch(ref)
        if not match:
            raise ValueError('请传入本次会话检索结果中的 ref。')
        path = self._path(match[1])
        if not path.is_file() or path.stat().st_size > 1_500_000:
            raise ValueError('该证据在当前会话中不可用，请重新检索。')
        result = SessionStore.read(path, {})
        if not isinstance(result, dict) or not isinstance(result.get('records'), list):
            raise ValueError('证据缓存损坏，请重新检索。')
        index = int(match[2]) - 1
        if index >= len(result['records']) or not isinstance(result['records'][index], dict):
            raise ValueError('未找到该记录编号。')
        provenance = {k: v for k, v in result.items() if k != 'records'}
        return {'ref': ref, 'retrieval': provenance, 'record': result['records'][index]}

    def store_payload(self, tool, version, data):
        """Only a short receipt crosses the wire. Use a fresh session-scoped ID per large result."""
        from revon.secrets import redact
        raw = json.dumps(redact(data), ensure_ascii=False, allow_nan=False, separators=(',', ':'))
        result = {'tool': tool, 'version': version}
        if len(raw) <= PAGE_SIZE:
            return {**result, 'data': json.loads(raw)}
        if len(raw.encode('utf-8')) > 2_000_000:
            raise ValueError('数据量过大，请缩小查询范围。')
        batch = uuid4().hex[:16]
        SessionStore.atomic(self._path('tu-' + batch), {**result, 'raw': raw})
        return self.page('U' + batch, 1)

    def page(self, ref, page):
        match = UNIVERSE_REF.fullmatch(ref)
        if not match or type(page) is not int or page < 1:
            raise ValueError('请提供当前会话中的 ToolUniverse 记录编号和正确页码。')
        path = self._path('tu-' + match[1])
        if not path.is_file() or path.stat().st_size > 4_100_000:
            raise ValueError('当前会话中没有该条 ToolUniverse 记录。')
        data = SessionStore.read(path, {})
        raw = data.get('raw') if isinstance(data, dict) else None
        if not isinstance(raw, str) or (page - 1) * PAGE_SIZE >= len(raw):
            raise ValueError('页码超过结果范围或记录已损坏。')
        return {'ref': ref, 'page': page, 'pages': (len(raw) + PAGE_SIZE - 1) // PAGE_SIZE,
                'tool': data['tool'], 'version': data['version'],
                'slice': raw[(page - 1)*PAGE_SIZE:page*PAGE_SIZE],
                'read': '需要更多内容时，用 keystone_science_read 传入 ref 和 page。'}

    def cite(self, args):
        """Only cite records we actually fetched. Report duplicates and missing markers."""
        entries, warnings, numbers = [], [], {}
        keys = {}
        for ref in args['refs']:
            item = self.read(ref)['record']
            key = item['doi'] or item['url']
            if key in keys:
                numbers[ref] = keys[key]
                warnings.append(f'{ref} 与第 {keys[key]} 条重复，已合并。')
                if item.get('retracted'):
                    warnings.append(f'[{keys[key]}] 另一来源标记为已撤稿，不能用作支持性证据。')
                continue
            n = len(entries) + 1
            keys[key] = numbers[ref] = n
            if item.get('retracted'):
                warnings.append(f'[{n}] 来源标记为已撤稿，不能用作支持性证据。')
            if item.get('update_notice'):
                warnings.append(f'[{n}] 属于更正或更新通知，请核对原文。')
            if item['kind'] == 'preprint':
                warnings.append(f'[{n}] 为预印本，请区分后续发表版本。')
            if not item['authors'] or not item['year'] or item['author_count'] > len(item['authors']):
                warnings.append(f'[{n}] 作者或年份信息不完整。')
            if args.get('format') == 'bibtex':
                entries.append(_bibtex(n, item))
            else:
                authors = ', '.join(item['authors'][:3]) + (' et al.' if item['author_count'] > 3 else '')
                parts = [authors, item['title'], item['venue'], str(item['year'] or ''), item['url']]
                entries.append(f'[{n}] ' + '. '.join(v for v in parts if v))
        result = dict(entries=entries, numbers=numbers, warnings=warnings)
        if 'markers' in args:
            used, known = set(args['markers']), set(keys.values())
            result.update(missing=sorted(used - known), uncited=sorted(known - used))
        return result


def _bibtex(n, item):
    # Do not pass TeX commands or unbalanced braces from remote titles through to a manuscript.
    def escape(value):
        return re.sub(r'[\\{}&%$#_^~]', lambda m: {
            '\\': r'\textbackslash{}', '^': r'\textasciicircum{}', '~': r'\textasciitilde{}'
        }.get(m[0], '\\' + m[0]), str(value))
    kind = {'article': 'article', 'journal-article': 'article', 'review': 'article',
            'proceedings-article': 'inproceedings'}.get(item['kind'], 'misc')
    venue = {'article': 'journal', 'inproceedings': 'booktitle'}.get(kind, 'howpublished')
    authors = ' and '.join(escape(a) for a in item['authors'])
    if item['author_count'] > len(item['authors']):
        authors += ' and others'
    fields = {'title': escape(item['title']), 'author': authors, 'year': item['year'],
              venue: escape(item['venue']), 'doi': escape(item['doi']), 'url': escape(item['url'])}
    if item.get('arxiv'):
        fields.update(archivePrefix='arXiv', eprint=escape(item['arxiv']))
    return '@' + kind + '{ref' + str(n) + ',\n' + ',\n'.join(
        f'  {key} = {{{value}}}' for key, value in fields.items() if value) + '\n}'

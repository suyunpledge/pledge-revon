"""Read-only scholarly metadata for Work. Only these four HTTPS origins are queried."""
from __future__ import annotations

import html
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.client import HTTPException
from itertools import zip_longest
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request
from xml.etree import ElementTree as ET

from revon.http_transport import RequestCancelled, open_response
from revon.public_search import clean_query
from revon.secrets import redact

_ENDPOINTS = {
    'Crossref': 'https://api.crossref.org/works',
    'OpenAlex': 'https://api.openalex.org/works',
    'arXiv': 'https://export.arxiv.org/api/query',
    'DataCite': 'https://api.datacite.org/dois',
}
SOURCES = tuple(_ENDPOINTS)
PROVIDERS = {'papers': ('Crossref', 'OpenAlex'), 'doi': ('Crossref', 'DataCite'),
             'preprints': ('arXiv',), 'datasets': ('DataCite',)}
_MAX_BYTES = 3_000_000
_ARXIV_LOCK = threading.Lock()
_arxiv_after = 0.0
_DOI = re.compile(r'10\.\d{4,9}/[^\s<>"\\]+', re.I)


def doi(value):
    value = re.sub(r'^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)', '', str(value or '').strip(), flags=re.I)
    if (not _DOI.fullmatch(value) or len(value) > 250 or '..' in value.split('/')
            or any(ord(c) < 32 for c in value)):
        return ''
    return value.lower()


def _text(value, limit=480):
    if not isinstance(value, str):
        return ''
    plain = re.sub(r'</?[a-zA-Z][^>]{0,250}>', ' ', html.unescape(value))
    return ' '.join(plain.split())[:limit]


def _first(items, default=''):
    return items[0] if isinstance(items, list) and items else default


def _record(db, title, year, authors, identifier, venue, kind, abstract, url='', **extra):
    title, key = _text(title), doi(identifier)
    if not title or not (key or url):
        return None
    author_names = [name for a in authors if (name := _text(a, 120))]
    summary = _text(abstract, 8001)
    item = dict(title=title, year=int(year) if re.fullmatch(r'\d{4}', str(year)) else None,
                authors=author_names[:40], author_count=len(author_names), venue=_text(venue, 180),
                kind=_text(kind, 70), doi=key, url=url or 'https://doi.org/' + quote(key, safe='/();:'),
                sources=[db], abstract=summary[:8000], abstract_truncated=len(summary) > 8000)
    if summary:
        item['abstract_source'] = db
    item.update({k: v for k, v in extra.items() if v is not None and v != ''})
    return item


def _crossref(row):
    dates = row.get('published') or row.get('issued') or {}
    year = _first(_first(dates.get('date-parts'), []))
    authors = (a.get('name') or ' '.join(filter(None, (a.get('given'), a.get('family'))))
               for a in row.get('author') or [])
    changes = [_text(v.get('type')) for v in row.get('update-to') or []]
    return _record('Crossref', _first(row.get('title')), year, authors, row.get('DOI'),
                   _first(row.get('container-title')) or row.get('publisher'),
                   row.get('type'), row.get('abstract'), update_notice=changes or None)


def _openalex(row):
    inverted = row.get('abstract_inverted_index') or {}
    tokens = sorted((p, word) for word, indices in inverted.items() for p in indices
                    if type(p) is int and 0 <= p < 8000)
    location = row.get('primary_location') or {}
    authors = ((a.get('author') or {}).get('display_name') for a in row.get('authorships') or [])
    identifier = str(row.get('id', ''))
    link = identifier if not row.get('doi') and re.fullmatch(r'https://openalex\.org/W\d+', identifier) else ''
    return _record('OpenAlex', row.get('title'), row.get('publication_year'), authors, row.get('doi'),
                   (location.get('source') or {}).get('display_name'), row.get('type'),
                   ' '.join(word for _, word in tokens), url=link,
                   openalex=identifier if re.fullmatch(r'https://openalex\.org/W\d+', identifier) else None,
                   retracted=row.get('is_retracted') if type(row.get('is_retracted')) is bool else None)


def _datacite(row):
    data = row['attributes']
    abstract = next((a.get('description') for a in data.get('descriptions') or []
                     if a.get('descriptionType') == 'Abstract'), '')
    rights = _first(data.get('rightsList'), {})
    return _record('DataCite', _first(data.get('titles'), {}).get('title'), data.get('publicationYear'),
                   (a.get('name') for a in data.get('creators') or []), data.get('doi'), data.get('publisher'),
                   (data.get('types') or {}).get('resourceTypeGeneral'), abstract,
                   license=_text(rights.get('rights') or rights.get('rightsIdentifier'), 150),
                   version=_text(data.get('version'), 50))


def _arxiv(raw):
    if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():
        raise ValueError('Invalid feed')
    ns = '{http://www.w3.org/2005/Atom}'
    feed = ET.fromstring(raw)
    if feed.tag != ns + 'feed':
        raise ValueError('Invalid feed')
    for entry in feed.findall(ns + 'entry'):
        doc = entry.findtext(ns + 'id', '').split('/abs/')[-1]
        if not re.fullmatch(r'(?:\d{4}\.\d{4,5}|[A-Za-z.-]+/\d{7})(?:v\d+)?', doc):
            raise ValueError('Invalid arXiv entry')
        yield _record('arXiv', entry.findtext(ns + 'title'), entry.findtext(ns + 'published', '')[:4],
                      (a.findtext(ns + 'name') for a in entry.findall(ns + 'author')),
                      entry.findtext('{http://arxiv.org/schemas/atom}doi'), 'arXiv', 'preprint',
                      entry.findtext(ns + 'summary'), url='https://arxiv.org/abs/' + doc, arxiv=doc)


def _request(db, query, limit, lo, hi, exact):
    url, params = _ENDPOINTS[db], {}
    if exact:
        if db not in ('Crossref', 'DataCite') or not doi(query):
            raise ValueError('无效的 DOI。')
        url += '/' + quote(doi(query), safe='/')
    elif db == 'Crossref':
        params = {'query.bibliographic': query, 'rows': limit}
        dates = [f'{k}-pub-date:{y}-{md}' for k, y, md in [('from', lo, '01-01'), ('until', hi, '12-31')] if y]
        params['filter'] = ','.join(['type:journal-article', 'type:proceedings-article', *dates])
    elif db == 'OpenAlex':
        params = {'search': query, 'per_page': limit,
                  'select': 'id,doi,title,publication_year,authorships,primary_location,abstract_inverted_index,is_retracted,type'}
        dates = [f'{k}_publication_date:{y}-{md}' for k, y, md in [('from', lo, '01-01'), ('to', hi, '12-31')] if y]
        params['filter'] = ','.join(['type:article|review', *dates])
    elif db == 'arXiv':
        terms = [w.replace('"', '') for w in query.split() if w.strip('"')]
        if not terms:
            raise ValueError('请输入检索词。')
        expr = ' AND '.join('all:"' + t + '"' for t in terms)
        if lo or hi:
            expr += f' AND submittedDate:[{lo or 1991}01010000 TO {hi or 2100}12312359]'
        params = {'search_query': expr, 'max_results': limit, 'sortBy': 'relevance'}
    elif db == 'DataCite':
        params = {'query': query, 'page[size]': limit, 'resource-type-id': 'dataset',
                  'fields[dois]': 'doi,titles,creators,publisher,publicationYear,types,descriptions,rightsList,version'}
        if lo or hi:
            params['query'] = f'({query}) AND publicationYear:[{lo or "*"} TO {hi or "*"}]'
    if params:
        url += '?' + urlencode(params)
    return Request(url, headers={'Accept': 'application/atom+xml' if db == 'arXiv' else 'application/json',
                                 'User-Agent': 'RevonResearch/1.0 (desktop scholarly metadata)'})


class _Deadline:
    """Interrupt even a stalled read through the desktop's cancellable HTTP transport."""
    def __init__(self, cancel, seconds):
        self.cancel, self.end = cancel, time.monotonic() + seconds

    def is_set(self):
        return self.cancel.is_set() or time.monotonic() >= self.end


def _get(request, cancel):
    timeout = 22 if request.host == 'api.datacite.org' else 14
    with open_response(request, timeout=timeout, cancel_event=_Deadline(cancel, timeout)) as response:
        data = response.read(_MAX_BYTES + 1)
    if len(data) > _MAX_BYTES:
        raise ValueError('response size')
    return data


def _fetch(db, query, limit, lo, hi, exact, cancel):
    global _arxiv_after
    req = _request(db, query, limit, lo, hi, exact)
    if db != 'arXiv':
        return _get(req, cancel)
    # arXiv asks for a single connection and a pause between requests.
    with _ARXIV_LOCK:
        if cancel.wait(max(0, _arxiv_after - time.monotonic())):
            raise RequestCancelled()
        try:
            return _get(req, cancel)
        finally:
            _arxiv_after = time.monotonic() + 3.1


def _source(db, query, limit, lo, hi, exact, cancel):
    try:
        raw = _fetch(db, query, limit, lo, hi, exact, cancel)
        if db == 'arXiv':
            rows = list(_arxiv(raw))
        else:
            payload = json.loads(raw)
            if db == 'Crossref':
                data = payload['message']
                rows = [_crossref(data)] if exact else [_crossref(r) for r in data['items'][:limit]]
            elif db == 'OpenAlex':
                rows = [_openalex(r) for r in payload['results'][:limit]]
            else:
                data = payload['data']
                rows = [_datacite(data)] if exact else [_datacite(r) for r in data[:limit]]
                if not exact:
                    rows = [r for r in rows if r and r['kind'].casefold() == 'dataset']
        if exact and (not rows or not rows[0] or rows[0]['doi'] != query):
            return [], '返回的 DOI 与请求不一致'
        return [r for r in rows[:limit] if r and (not (lo or hi) or
                (r['year'] and (lo or 0) <= r['year'] <= (hi or 9999)))], ''
    except HTTPError as exc:
        return [], f'HTTP {exc.code}'
    except (RequestCancelled, TimeoutError):
        return [], '请求已取消' if cancel.is_set() else '超时'
    except (OSError, HTTPException):
        return [], '网络连接失败'
    except (ValueError, KeyError, AttributeError, IndexError, TypeError, RecursionError, ET.ParseError):
        return [], '来源数据格式异常或体积过大'


def _merge(batches):
    """Interleave providers by native relevance. Never collapse two distinct DOIs."""
    merged = {}
    for group in zip_longest(*batches):
        for row in group:
            if not row:
                continue
            key = row['doi'] or row['url']
            if key not in merged:
                merged[key] = row
                continue
            current = merged[key]
            for db in row['sources']:
                if db not in current['sources']:
                    current['sources'].append(db)
            if len(row['abstract']) > len(current['abstract']):
                current.update(abstract=row['abstract'], abstract_truncated=row['abstract_truncated'],
                               abstract_source=row['abstract_source'])
            for field in ('openalex', 'retracted', 'update_notice'):
                if field in row:
                    current[field] = row[field]
            for field in ('title', 'year'):
                if current[field] and row[field] and str(current[field]).casefold() != str(row[field]).casefold():
                    current.setdefault('alternatives', {})[field] = row[field]
    return list(merged.values())


def query_sources(args, cancel, sources=SOURCES):
    """Run one named lookup. No URL, authorization header or local path comes from the model."""
    query = clean_query(args['query'])
    if redact(query) != query or 'SECRET_REF' in query or re.search(r'(?i)(?:\b[a-z]:[\\/]|file://|\\{2}[^\\]+\\)', query):
        raise ValueError('检索时只传公开的检索词或 DOI，请移除凭据与文件路径。')
    tool, limit = args['tool'], args.get('limit', 5)
    lo, hi = args.get('start_year'), args.get('end_year')
    if lo and hi and lo > hi:
        raise ValueError('起始年份不能晚于结束年份。')
    providers = [db for db in PROVIDERS[tool] if db in sources]
    if not providers:
        raise ValueError('此类检索的数据源已关闭，可在 Work 工具的科研助手页开启。')
    exact = tool == 'doi'
    if exact:
        query = doi(query)
        if not query:
            raise ValueError('请提供可核验的完整 DOI 或 doi.org 链接。')
    elif tool == 'papers':
        db = args.get('database', 'both')
        if db != 'both':
            if db not in providers:
                raise ValueError('所选论文来源未启用。')
            providers = [db]
    if cancel.is_set():
        raise RequestCancelled()
    batches, status = [], {}
    if tool == 'papers' and len(providers) == 2:
        with ThreadPoolExecutor(2, thread_name_prefix='revon-papers') as pool:
            results = list(pool.map(lambda db: _source(db, query, limit, lo, hi, False, cancel), providers))
    else:
        results = []
        for db in providers:
            if cancel.is_set():
                raise RequestCancelled()
            result = _source(db, query, limit, lo, hi, exact, cancel)
            results.append(result)
            if exact and result[0]:
                break
    if cancel.is_set():
        raise RequestCancelled()
    for db, (records, error) in zip(providers, results):
        status[db] = {'error': error} if error else {'count': len(records)}
        batches.append(records)
    if all('error' in entry for entry in status.values()):
        details = '、'.join(f"{db} {entry['error']}" for db, entry in status.items())
        raise ValueError(('未核验 DOI。' if exact else '未取回资料。') + details)
    merged = _merge(batches)
    return dict(tool=tool, query=query, sources=status, retrieved_utc=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                records=merged[:limit], more_fetched=len(merged) > limit,
                **{k: args[k] for k in ('start_year', 'end_year', 'database', 'limit') if k in args})

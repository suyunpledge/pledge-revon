"""Search the pinned metadata locally. Inflate a specification only for its exact name."""
import hashlib
import io
import json
import math
import re
import zipfile
from functools import lru_cache
from pathlib import Path

from revon.secrets import redact
from .release import INDEX_SHA, VERSION

LIBRARY = 'ToolUniverse'
_PREFIX = 'tu:'
_FAMILIES = {'crossref': 'Crossref', 'retraction': 'Crossref', 'openalex': 'OpenAlex',
             'datacite': 'DataCite', 'arxiv': 'arXiv'}
_PRIVATE = re.compile(r'(^|_)(url|uri|host|file|path|dir|directory|token|email|shell|command|key|script|'
                      r'username|password|endpoint|credentials|auth|proxy|headers|payload|python|sql)($|_)', re.I)
_LOCAL = re.compile(r'(?i)(?:\b[a-z]:[\\/]|file://|\\\\|(?:^|/)\.\.(?:/|$)|https?://|secret_ref|-----begin .*key)')
_TAGS = {
    '统计 卡方 拟合 检验 回归 相关性 t检验 方差': 'statistics_test',
    '荟萃 元分析 异质性 效应量 meta分析': 'metaanalysis',
    '样本量 效能 功效 检验力': 'poweranalysis',
    '缺失 数据质量 异常值': 'dataquality',
    '生存曲线 生存分析': 'survival',
    '分类 曲线下面积': 'roc_analysis',
    '论文 文献 检索 学术': 'search_works search_articles search_papers literature_search',
    '引用 引文 被引 参考文献': 'opencitations citations references',
    '作者 学者': 'authors orcid',
    '撤稿 更正': 'retraction',
    '预印本': 'arxiv preprints',
    '科研数据 数据集 开放数据': 'dataset zenodo datacite',
    '商业 经济 人口 国内生产总值 世界银行 世行 国家 教育': 'worldbank',
    '气温 降雨 气象 天气 气候 历史气温': 'openmeteo open_meteo weather',
    '空气质量 空气污染': 'airquality air_quality',
    '海洋 水温 水文 海水': 'marine usgswater ocean',
    '地震 震级 震源': 'earthquake',
    '海拔 高程 地形': 'elevation topodata',
    '日出 日落': 'sunrise',
    '天文 行星 恒星 星系 宇宙 系外 天体': 'nasaexoplanet simbad sdss planet',
    '太阳耀斑 空间天气 太阳风 地磁': 'donki',
    '月球 小行星 星历': 'horizons sbdb',
    '维基 百科': 'wikipedia wikidata',
    '生态 分布 多样性 物种': 'gbif inaturalist',
    '物理 高能': 'inspirehep',
    '晶体 材料': 'aflow cod_',
}
_FEATURED = ('Statistics_test', 'MetaAnalysis_run', 'PowerAnalysis_two_means', 'DataQuality_assess',
             'SemanticScholar_search_authors', 'OpenCitations_get_citations', 'WorldBank_get_indicator',
             'OpenMeteo_get_historical_weather', 'USGS_query_earthquakes', 'Zenodo_search_records')


@lru_cache(maxsize=1)
def _index():
    data = Path(__file__).with_name('catalog.zip').read_bytes()
    if hashlib.sha256(data).hexdigest() != INDEX_SHA:
        raise ValueError('ToolUniverse 本机目录校验失败。')
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        rows = json.loads(z.read('index.json'))
    return data, rows


def _has(stem, sources):
    return LIBRARY in sources and _FAMILIES.get(stem, LIBRARY) in sources


def search(query, sources, limit=4, offset=0):
    if LIBRARY not in sources:
        raise ValueError('请在 Work 工具的科研助手页启用 ToolUniverse。')
    q = query.strip().casefold().removeprefix(_PREFIX)
    tokens = set(re.findall(r'[a-z0-9]+', q)) - {'tooluniverse', 'tu', 'the', 'for', 'tool', 'tools'}
    tags = {term for keys, terms in _TAGS.items() if any(k in q for k in keys.split()) for term in terms.split()}
    hits = []
    _, rows = _index()
    category_filter = q if q and any(row[1] == q for row in rows.values()) else None
    for name, (stem, category, desc) in rows.items():
        if category_filter and category != category_filter:
            continue
        lower = name.casefold()
        if not category:
            if lower == q:
                return {'tools': [], 'notice': '该条目仅收录于官方目录，本机未开放该执行方式。'}
            continue
        if not _has(stem, sources):
            continue
        key = lower + ' ' + stem
        words = set(re.findall('[a-z0-9]+', key))
        body = desc.casefold()
        if not q:
            score = 100 - _FEATURED.index(name) if name in _FEATURED else 0
        else:
            score = 10000 if lower == q else 0
            score += 250 if q in key else 0
            score += 100 if q in category else 0
            score += sum(60 if t in key else 9 if t in body else 0 for t in tags)
            score += sum(40 if t in words else 18 if t in key else 3 if t in body else 0 for t in tokens)
            if not score:
                continue
        hits.append((-score, name, category, desc))
    hits.sort()
    page = hits[offset:offset+limit]
    result = {'library': LIBRARY, 'version': VERSION, 'matches': len(hits), 'tools': [
        {'tool': _PREFIX+n, 'category': category, 'description': desc[:132]}
        for _, n, category, desc in page]}
    if offset + len(page) < len(hits):
        result['next_offset'] = offset + len(page)
    if not page:
        result['notice'] = '未匹配到当前可用的工具，试用简短英文关键词或检查来源开关。'
    return result


def config_for(tool, sources):
    if not isinstance(tool, str) or not re.fullmatch(r'tu:[A-Za-z0-9_.-]{2,140}', tool):
        raise ValueError('请使用检索返回的 tu: 工具名。')
    name = tool[len(_PREFIX):]
    data, rows = _index()
    row = rows.get(name)
    if not row or not row[1] or not _has(row[0], sources):
        raise ValueError('工具未开放或所需来源已停用。')
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        config = json.loads(z.read(name + '.json'))
    if config['name'] != name:
        raise ValueError('工具标识与目录不一致。')
    params = config['parameter']
    params['properties'] = {k: v for k, v in params['properties'].items() if not _PRIVATE.search(k)}
    if config['type'] == 'DataQualityTool':
        params['properties']['data'] = {'type':'array','items':{'type':'object'},'minItems':1,
                                        'description':'JSON records only. Never pass files.'}
    params['additionalProperties'] = False
    return config


def info(tool, sources):
    cfg = config_for(tool, sources)
    local = _index()[1][cfg['name']][1] == '统计分析'
    return {'tool': tool, 'provider': LIBRARY, 'version': VERSION,
            'mode': '本机计算' if local else '公开接口查询',
            'description': cfg['description'][:350], 'arguments': cfg['parameter']}


def validate(config, args):
    if not isinstance(args, dict) or len(args) > 64:
        raise ValueError('请按工具规格传入 arguments 对象。')
    schema = config['parameter']
    if set(args) - schema['properties'].keys() or set(schema.get('required',[])) - args.keys():
        raise ValueError('缺少必填参数或出现未开放的字段，请先查 science_info。')
    raw = json.dumps(args, allow_nan=False, ensure_ascii=False)
    if len(raw.encode('utf8')) > 50000 or redact(raw) != raw:
        raise ValueError('参数过长或包含私密信息。')
    def check(value, depth=0):
        if depth > 7:
            raise ValueError('参数嵌套过深。')
        if isinstance(value, str):
            if len(value) > 3500 or _LOCAL.search(value) or '\x00' in value:
                raise ValueError('仅支持公开标识、关键词和数值，请勿传入地址、文件或凭据。')
        elif isinstance(value, list):
            if len(value) > 2000:
                raise ValueError('单次分析最多接收 2000 条记录。')
            for part in value:
                check(part, depth+1)
        elif isinstance(value, dict):
            for k, v in value.items():
                if not isinstance(k, str) or _PRIVATE.search(k):
                    raise ValueError('参数包含不支持的字段。')
                check(v, depth+1)
        elif isinstance(value, float) and not math.isfinite(value):
            raise ValueError('只支持有限数值。')
    check(args)
    if config['type']=='DataQualityTool' and not isinstance(args.get('data'), list):
        raise ValueError('数据质量检查只接收记录数组。')
    for k in ('limit','page_size','per_page','max_results','max_records'):
        if k in args and (type(args[k]) is not int or not 1 <= args[k] <= 100):
            raise ValueError('每次查询最多 100 项，请分页读取。')

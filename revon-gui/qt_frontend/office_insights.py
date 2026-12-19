"""Read only the selected cells, including computed values, with a bounded chart suggestion."""
import json
import math
import re

from .office_formats import col_name, col_num
from .office_values import numeric

REGION = re.compile(r"(?:(T[1-9][0-9]?)\.)?([A-Z]{1,2})([1-9][0-9]{0,3}):([A-Z]{1,2})([1-9][0-9]{0,3})\Z")
TEXT = {
    "document": re.compile(r"P\d+"),
    "spreadsheet": re.compile(r"(?:T\d+\.)?[A-Z]{1,2}\d+"),
    "presentation": re.compile(r"S\d+(?:\.(?:body|right|notes))?"),
}


def find_text(doc, query, offset=0, *, editor=False):
    """Literal matches in editable text only. Keep formulas and serialized design data intact."""
    if not isinstance(query, str) or not 1 <= len(query) <= 200:
        raise ValueError("查找内容应为 1 至 200 个字符。")
    pattern = TEXT[doc["kind"]]
    hits, keys = [], []
    total = 0
    for key, value in doc["fields"].items():
        if not pattern.fullmatch(key) or query not in value:
            continue
        if doc["kind"] == "spreadsheet" and value.startswith("="):
            continue
        count = value.count(query)
        if offset <= len(keys) < offset + 20:
            start = max(0, value.index(query) - 50) if len(value) > 512 else 0
            hits.append(dict(field=key, count=count, value=value[start:start+512],
                             truncated=len(value) > 512, start=start))
        total += count
        keys.append(key)
    result = dict(query=query, matches=total, field_count=len(keys), hits=hits,
                  next_offset=offset + 20 if offset + 20 < len(keys) else None)
    if editor:
        result["keys"] = keys if len(keys) <= 1200 else []
    return result


def analyze(fields, computed, region, offset=0):
    match = REGION.fullmatch(region.upper()) if isinstance(region, str) else None
    if not match:
        raise ValueError("请输入矩形区域，例如 A1:B8 或 T2.C1:D20。")
    sheet, a, top, b, end = match.groups()
    sheet = sheet or "T1"
    prefix = "" if sheet == "T1" else sheet + "."
    left, right = col_num(a), col_num(b)
    top, end = int(top), int(end)
    count = (right - left + 1) * (end - top + 1)
    if left > right or top > end or count > 5000:
        raise ValueError("请从左上到右下选择最多 5000 个单元格。")
    nums, page, errors = [], [], []
    populated = index = 0
    for row in range(top, end + 1):
        for col in range(left, right + 1):
            key = prefix + col_name(col) + str(row)
            raw = fields.get(key, "")
            value = computed.get(key, raw)
            populated += bool(raw)
            number = numeric(value)
            if number is not None:
                nums.append(number)
            if value == "#ERROR!" and raw.startswith("="):
                errors.append(key)
            if offset <= index < offset + 40:
                page.append(dict(field=key, raw=raw[:512], value=value[:512], truncated=len(raw) > 512))
            index += 1
    total = sum(nums)
    stats = dict(cells=count, populated=populated, numbers=len(nums), errors=len(errors),
                 error_cells=errors[:10], sum=total if math.isfinite(total) else None,
                 average=total / len(nums) if math.isfinite(total) and nums else None,
                 min=min(nums, default=None), max=max(nums, default=None))
    result = dict(range=region.upper(), stats=stats, cells=page,
                  next_offset=offset + 40 if offset + 40 < count else None)
    if right != left + 1 or not 2 <= end - top + 1 <= 101:
        return result

    def pair(row):
        return tuple(computed.get(key, fields.get(key, "")).strip()
                     for key in (prefix + a + str(row), prefix + b + str(row)))

    x, y = pair(top)
    header = bool(y) and numeric(y) is None and y != "#ERROR!" and not fields.get(prefix + b + str(top), "").startswith("=")
    start = top + int(header)
    if not 2 <= end - start + 1 <= 100:
        return result
    valid = [(name, value) for name, value in map(pair, range(start, end + 1))
             if name and name != "#ERROR!" and numeric(value) is not None]
    if len(valid) < 2:
        return result
    xs = [numeric(name) for name, _ in valid]
    if None in xs:
        style, reason = "column", "按分类比较数值"
    elif all(l < r for l, r in zip(xs, xs[1:])):
        style, reason = "line", "横轴递增，展示变化趋势"
    else:
        style, reason = "scatter", "横轴无序或重复，展示数值分布"
    spec = dict(xRange=f"{a}{start}:{a}{end}", yRange=f"{b}{start}:{b}{end}",
                style=style, labels=len(valid) <= 10, color="#287F79")
    if header:
        spec.update(title=" ".join(y.split())[:80], xTitle=" ".join(x.split())[:80])
    result["recommendation"] = dict(field=sheet + ".chart", reason=reason, header=header,
                                    skipped=end - start + 1 - len(valid),
                                    value=json.dumps(spec, ensure_ascii=False, separators=(",", ":")))
    return result

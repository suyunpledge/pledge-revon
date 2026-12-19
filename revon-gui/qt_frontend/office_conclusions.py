"""Evidence for category-chart commentary. Never infer time from category order."""
import math
import re

from .office_charts import cells
from .office_formats import col_name, col_num
from .office_values import numeric

_PERIOD = re.compile(r"(?:(\d{4})年?)?(?:第?([一二三四1-4])季度|Q([1-4])|(0?[1-9]|1[0-2])月)", re.I)
_TREND = re.compile(r"增长|上升|上涨|提升|改善|增加|走高|回升|下滑|下降|下跌|减少|走低|恶化|"
                    r"平稳|稳中|持续|稳定|趋势|环比|同比|较上|比上|回暖|复苏|攀升|放缓|(?<!保)持平|稳步")
_CAVEAT = re.compile(r"(?:尚无|没有|缺少|缺乏|缺失|不足|不支持|无法|不能|不可|不宜|难以|未能|未提供|"
                      r"不代表|并非|并未|不能据此|无历史|无可比|无上期|不作|不作出|不做|不下).{0,26}")
_NUMBER = r"[+\-]?(?:\d+(?:\.\d+)?|\.\d+)"
_ALL = re.compile(r"各(?:个)?(?:区域|地区|区|地|项|分类)|所有|全(?:部|线|面)|均|都")
_BODY = re.compile(r"P[1-9]\d*|S[1-9]\d*(?:\.(?:body|right|notes))?")


def _period(header):
    matches = list(_PERIOD.finditer(header))
    if len(matches) != 1:
        return None
    match = matches[0]
    year, quarter, q, month = match.groups()
    metric = (header[:match.start()] + header[match.end():]).strip(" -_/()（）")
    size = 12 if month else 4
    number = month or q or quarter.translate(str.maketrans("一二三四", "1234"))
    return (metric, size, bool(year)), int(year or 0) * size + int(number)


def chart_evidence(field, spec, fields, computed):
    """Only adjacent, consecutive periods of the same metric in the same rows qualify."""
    if spec.get("style") != "column" or "expression" in spec:
        return None
    prefix = "" if field == "T1.chart" else field.split(".")[0] + "."

    def value(key):
        key = prefix + key
        return computed.get(key, fields.get(key, "")).strip()

    xs, ys = cells(spec["xRange"]), cells(spec["yRange"])
    labels, values = list(map(value, xs)), [numeric(value(y)) for y in ys]
    if (any(not x or x == "#ERROR!" or len(x) > 120 for x in labels)
            or len(set(labels)) != len(labels) or None in values):
        return None
    rows = [re.search(r"\d+", y)[0] for y in ys]
    col = col_num(ys[0][:-len(rows[0])])
    header = str(int(rows[0]) - 1)
    period = _period(value(col_name(col) + header)) if header != "0" else None
    history = [values]
    for previous in range(col - 1, max(0, col - 3), -1):
        name = col_name(previous)
        if (not period or _period(value(name + header)) != (period[0], period[1] - len(history))
                or any(name + row in xs for row in rows)):
            break
        before = [numeric(value(name + row)) for row in rows]
        if None in before:
            break
        history.insert(0, before)
    count = len(history)
    rising = count >= 2 and all(a < b for left, right in zip(history, history[1:]) for a, b in zip(left, right))
    steady = count == 3 and rising and all(math.isclose(b - a, c - b, rel_tol=1e-9)
                                          for a, b, c in zip(*history))
    latest = count >= 2 and all(a < b for a, b in zip(*history[-2:]))
    trend = ("连续三期各项均等额增长" if steady else
             "仅有一期可比数据，无法判断增长趋势" if count == 1 else
             "各项较上期均上升" if latest else "最近两期并非各项均上升")
    data = dict(zip(labels, values))
    negatives = [key for key in labels if data[key] < 0]
    show = labels if len(labels) <= 8 else list(dict.fromkeys(negatives[:2] + [max(data, key=data.get)]))
    sentence = "、".join(f"{key} {value(y)}" for key, y in zip(labels, ys) if key in show)
    return dict(periods=count, values=data, negative=negatives, steady_growth=steady,
                history=[dict(zip(labels, period_values)) for period_values in history],
                consecutive_growth=rising, latest_growth=latest,
                summary=f"本期{sentence}。{trend}。")


def _trend_problem(clause, facts, subject):
    if facts["periods"] == 1:
        return "只有一期，没有可比历史，无法判断增长或稳定性"
    if re.search(r"同比|增长率|%|放缓|负增长", clause):
        return "比较范围或变化幅度尚未核实"
    if _ALL.search(clause):
        if re.search(r"下降|下滑|下跌|减少|走低|恶化|(?<!保)持平", clause):
            return "缺少全体下降或持平的核验依据"
        if re.search(r"平稳|稳定|稳步|等额|均匀", clause) and not facts["steady_growth"]:
            return "没有连续三期且逐项等额上升的证据"
        if re.search(r"持续|连续|一直", clause) and not (facts["periods"] >= 3 and facts["consecutive_growth"]):
            return "连续增长证据不足"
        if not facts["latest_growth"]:
            return "最近两期存在未上升的类别"
        if re.search(r"(?:上升|增加|增长)\s*[+\-\d]", clause):
            return "没有核实每一项的增长幅度"
        return ""
    change = re.search(r"(上升|增加|增长|下降|减少|下滑)\s*("+_NUMBER+r")?(?![\d.])", clause)
    if not subject or not change or re.search(r"稳定|平稳|连续|持续|稳步|同比", clause):
        return "缺少与该趋势描述对应的分组证据"
    previous, current = [p[subject] for p in facts["history"][-2:]]
    delta = current - previous
    if change[1] in ("下降", "减少", "下滑"):
        delta = -delta
    if delta <= 0 or (change[2] and not math.isclose(delta, float(change[2]))):
        return f"{subject}最近两期为{previous:g}→{current:g}"
    return ""


def _inspect(text, facts):
    """Check matching factual clauses only. Unknown prose never counts as a supporting fact."""
    data = facts["values"]
    text = text.replace("−", "-").replace("－", "-")
    if text.strip() == facts["summary"]:
        return [], len(data)
    issues, supported = [], 0
    subject = None
    for clause in re.split(r"([。！？；;\n])|[，,]|但是|然而|但|却", text):
        if not clause:
            continue
        if clause in "。！？；;\n":
            subject = None
            continue
        if not clause.strip():
            continue
        mentioned = [k for k in data if k in clause]
        if mentioned:
            subject = mentioned[0] if len(mentioned) == 1 else None
        if re.search(r"符合预期|达到预期|超出预期|达标|完成目标", clause) and not _CAVEAT.search(clause):
            issues.append("没有核验目标或预期基准")
        all_items = _ALL.search(clause)
        if not _CAVEAT.search(clause):
            if all_items and re.search(r"(?:为|是|均|都|呈|实现|全部|全线)?正(?:数|值|增|向)|为正|大于零|高于零", clause):
                if any(v <= 0 for v in data.values()):
                    issues.append("存在非正值，不能称全部为正")
                else:
                    supported += 1
            if _TREND.search(clause) and not clause.endswith(("趋势分析", "趋势图", "增长情况")):
                problem = _trend_problem(clause, facts, subject)
                if problem:
                    issues.append(problem)
                else:
                    supported += 1
        for label, expected in data.items():
            if label not in clause:
                continue
            tail = clause.partition(label)[2].lstrip("地区区域的 \t")
            match = re.match(r"(?:(?:本期|当期|本季|最新|实际|净增|净减|订单|录得|[量为是共计数值的:：=（(])\s*)*"
                             r"("+_NUMBER+r")", tail)
            if match:
                number = numeric(match[1])
                if number is not None and "净减" in tail[:match.start(1)]:
                    number = -number
                if number != expected or tail[match.end():].startswith(("%", "万", "亿")):
                    issues.append(f"{label}本期实际为{expected:g}")
                else:
                    supported += 1
            sign = re.match(r"(?:本期|净增|订单|量|为|是|呈|仍|数值)*(负|正)", tail)
            if sign:
                negative = sign[1] == "负"
                if (negative and expected >= 0) or (not negative and expected <= 0):
                    issues.append(f"{label}本期实际为{expected:g}")
                else:
                    supported += 1
    return list(dict.fromkeys(issues)), supported


def audit_body(doc, field, facts):
    """Bind slide text to its own slide. Do not guess paragraph ownership across charts."""
    if not facts:
        return dict(verified=False, issues=["分类或数值缺失、重复，或不是分类图"])
    page = field.split(".")[0]
    if page.startswith("P") and sum(k.endswith(".chart") for k in doc["fields"]) > 1:
        return dict(verified=False, issues=["多张文档图表，无法确定正文归属"])
    issues, checked, bad = [], [], []
    for key, text in doc["fields"].items():
        if not _BODY.fullmatch(key) or (page.startswith("S") and key.split(".")[0] != page):
            continue
        errors, hits = _inspect(text, facts)
        if errors:
            bad.append(key)
            issues.extend(f"{key} · {error}" for error in errors)
        elif hits:
            checked.append(key)
    context = f"{facts['periods']} 期可比数据"
    if facts["negative"]:
        context += "，负值 " + "、".join(f"{n} {facts['values'][n]:g}" for n in facts["negative"][:4])
    if facts["periods"] > 1:
        context += "，" + ("连续三期均等额上升" if facts["steady_growth"] else
                           "各项较上期上升" if facts["latest_growth"] else "存在未上升的类别")
        if facts["negative"]:
            key = facts["negative"][0]
            context += "，" + key + " " + "→".join(f"{v[key]:g}" for v in facts["history"])
    signed = ""
    if facts["negative"]:
        key = facts["negative"][0]
        series = [row[key] for row in facts["history"]]
        signed = f"{key}为负值。"
        if len(series) > 1:
            delta = series[-1] - series[-2]
            comparison = "与上期持平" if not delta else ("较上期增加" if delta > 0 else "较上期减少") + f" {abs(delta):g}"
            signed = key + " " + "→".join(f"{v:g}" for v in series) + f"，本期为负值，{comparison}。"
            if facts["steady_growth"]:
                signed += "这里的上升指各期数值的变化，并不表示当期数值为正。"
    return dict(verified=bool(checked) and not issues, checked=checked[:12], issues=issues[:8],
                invalid_fields=bad[:12], evidence=context, suggested_text=facts["summary"], signed=signed)

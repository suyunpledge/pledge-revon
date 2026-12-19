"""An explicitly refreshed snapshot of a saved worksheet chart. Rendering never opens a source file."""
import json
import re

from .office_charts import CHART_FIELD, cells, chart_scene, parse_chart

EMBED = re.compile(r"(?:P[1-9][0-9]{0,3}|S[1-9][0-9]{0,2})\.chart\Z")
REFERENCE = {"source", "chart", "version"}


def reference(sheet, field):
    return dict(source=sheet["id"], chart=field, version=sheet["version"])


def _parse(raw, *, offline=False):
    if not isinstance(raw, str) or len(raw) > 32000:
        raise ValueError("嵌入图表过大或无效。")
    data = json.loads(raw)
    if offline and isinstance(data, dict) and set(data) == {"chart", "spec", "data"} and data["chart"] == "T1.chart":
        return data
    if (not isinstance(data, dict) or not isinstance(data.get("source"), str)
            or not re.fullmatch(r"[0-9a-f]{32}\.ksheet", data["source"])
            or not isinstance(data.get("chart"), str) or not CHART_FIELD.fullmatch(data["chart"])
            or type(data.get("version")) is not int or data["version"] < 1):
        raise ValueError("请使用工作表图表的 source、chart 和 version。")
    return data


def _keys(field, spec):
    if "expression" in spec:
        return set()
    prefix = "" if field == "T1.chart" else field.split(".")[0] + "."
    return {prefix + cell for key in ("xRange", "yRange") for cell in cells(spec[key])}


def snapshot(raw):
    data = _parse(raw, offline=True)
    if not isinstance(data.get("data"), dict) or set(data) not in (
            REFERENCE | {"spec", "data"}, {"chart", "spec", "data"}):
        raise ValueError("缺少嵌入图表数据。")
    spec = parse_chart(json.dumps(data["spec"], ensure_ascii=False, separators=(",", ":")))
    if (_keys(data["chart"], spec) != data["data"].keys()
            or any(not isinstance(v, str) or len(v) > 120 for v in data["data"].values())):
        raise ValueError("嵌入图表的数据与区域不匹配。")
    return data


def capture(store, raw):
    from .office_formats import calculated

    ref = _parse(raw)
    if set(ref) != REFERENCE:
        raise ValueError("插入图表只需提供 source、chart 和 version。")
    sheet = store.load(ref["source"])
    field = ref["chart"]
    if sheet["version"] != ref["version"] or field not in sheet["fields"]:
        raise ValueError("来源工作表已变化，请重新选取图表。")
    fields = sheet["fields"]
    spec = parse_chart(fields[field])
    computed = calculated(fields)
    data = {k: computed.get(k, fields.get(k, "")) for k in sorted(_keys(field, spec))}
    value = json.dumps(dict(**ref, spec=spec, data=data), ensure_ascii=False, separators=(",", ":"))
    if not embedded_scene(value)["audit"]["plotted"]:
        raise ValueError("来源图表没有可绘制的数据。")
    return value


def embedded_scene(raw):
    saved = snapshot(raw)
    scene = chart_scene(saved["chart"], saved["spec"], saved["data"], {})
    scene["source"] = {k: saved[k] for k in REFERENCE} if "source" in saved else None
    return scene


def prepare(store, args):
    """Resolve source references once, before the ordinary review/version/write path."""
    def resolve(key, value):
        if isinstance(key, str) and EMBED.fullmatch(key) and value is not None:
            return capture(store, value)
        return value

    result = args.copy()
    for name in ("fields", "suggestions"):
        if isinstance(args.get(name), dict):
            result[name] = {key: resolve(key, value) for key, value in args[name].items()}
    if isinstance(args.get("changes"), list):
        result["changes"] = [
            dict(edit, value=resolve(edit.get("field"), edit["value"]))
            if isinstance(edit, dict) and "value" in edit else edit for edit in args["changes"]
        ]
    return result

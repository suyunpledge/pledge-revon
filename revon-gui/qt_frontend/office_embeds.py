"""An explicitly refreshed snapshot of a saved worksheet chart. Rendering never opens a source file."""
import json
import re

from .office_charts import CHART_FIELD, cells, chart_scene, parse_chart

EMBED = re.compile(r"(?:P[1-9][0-9]{0,3}|S[1-9][0-9]{0,2})\.chart\Z")
REFERENCE = {"source", "chart", "version"}


def reference(sheet, field):
    return dict(source=sheet["id"], chart=field, version=sheet["version"])


def compact_field(field, raw):
    """Work edits use the same short handle as insertion. Keep offline charts intact."""
    if EMBED.fullmatch(field):
        saved = snapshot(raw)
        if "source" in saved:
            return json.dumps({k: saved[k] for k in ("source", "chart", "version")}, separators=(",", ":"))
    return raw


def tool_fields(store, args):
    """Accept unambiguous editor aliases and expand version-pinned before handles."""
    def address(key):
        if isinstance(key, str):
            match = re.fullmatch(r"(P[1-9]\d*)\.text|(S[1-9]\d*)\.title", key)
            if match:
                return match[1] or match[2]
        return key

    result = args.copy()
    for name in ("fields", "suggestions"):
        if isinstance(args.get(name), dict):
            result[name] = {address(k): v for k, v in args[name].items()}
            if len(result[name]) != len(args[name]):
                raise ValueError("同一字段只能填写一次。")
    if isinstance(args.get("changes"), list):
        doc = None
        result["changes"] = []
        for edit in args["changes"]:
            if isinstance(edit, dict) and isinstance(edit.get("field"), str):
                key = address(edit["field"])
                edit = dict(edit, field=key)
                if EMBED.fullmatch(key) and isinstance(edit.get("before"), str):
                    doc = doc or store.load(args["id"])
                    raw = doc["fields"].get(key)
                    if raw and doc["version"] == args.get("version") and compact_field(key, raw) == edit["before"]:
                        # The transaction still compares the full original under its document lock.
                        edit["before"] = raw
            result["changes"].append(edit)
    return result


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
    return _capture(sheet, ref, calculated(sheet["fields"]))


def _capture(sheet, ref, computed):
    field = ref["chart"]
    if sheet["version"] != ref["version"] or field not in sheet["fields"]:
        raise ValueError("来源工作表已变化，请重新选取图表。")
    fields = sheet["fields"]
    spec = parse_chart(fields[field])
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


def source_report(store, doc, field):
    """Compare the snapshot and the saved prose against the same fresh source read."""
    from .office_conclusions import audit_body, chart_evidence
    from .office_formats import calculated

    saved = snapshot(doc["fields"][field])
    if "source" not in saved:
        return {"source_current": False}
    try:
        sheet = store.load(saved["source"])
        ref = reference(sheet, saved["chart"])
        computed = calculated(sheet["fields"])
        live = json.loads(_capture(sheet, ref, computed))
        facts = chart_evidence(ref["chart"], live["spec"], sheet["fields"], computed)
        handle = json.dumps(ref, separators=(",", ":"))
        report = dict(source_current=saved == live, latest_embed=handle, body_audit=audit_body(doc, field, facts))
        if doc.get("mode") == "suggest" and not doc.get("pending"):
            if saved != live:
                report["refresh_suggestion"] = dict(id=doc["id"], version=doc["version"], suggestions={field: handle})
            bad = report["body_audit"].get("invalid_fields", [])
            if len(bad) == 1 and re.fullmatch(r"P[1-9]\d*|S[1-9]\d*\.body", bad[0]):
                text = doc["fields"][bad[0]]
                if (len(text) <= 240 and "\n" not in text and doc["fields"].get(bad[0] + ".style") != "heading"):
                    report["summary_suggestion"] = dict(id=doc["id"], version=doc["version"],
                        summary=dict(field=bad[0], chart=field, source_version=ref["version"]))
        return report
    except (OSError, ValueError, KeyError, TypeError):
        return {"source_current": False}


def expand_summary(store, args):
    """Resolve a short suggestion against a fresh snapshot. Never bypass review or accept a stale handle."""
    doc = store.load(args["id"])
    request = args["summary"]
    field = request.get("chart") if isinstance(request, dict) else None
    if not isinstance(field, str) or not EMBED.fullmatch(field) or field not in doc["fields"]:
        raise ValueError("请先读取已嵌入的图表。")
    report = source_report(store, doc, field)
    if args != report.get("summary_suggestion"):
        raise ValueError("正文、版本或审核状态已变化，请重新读取图表及正文后再提交。")
    return dict(id=doc["id"], version=doc["version"],
                suggestions={request["field"]: report["body_audit"]["suggested_text"]})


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

"""Built-in Office model shared by the local editor and the Work conversation."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from threading import Event, Lock
from uuid import uuid4
from zipfile import BadZipFile

from PySide6.QtCore import QObject, QThread, QUrl, Signal, Slot

from .local_tool_runtime import ToolFailure
from .office_workspace import EXTENSIONS, OfficeWorkspace, apply_values
from .office_formats import calculated, export_file, import_file
from .office_charts import CHART_FIELD, chart_scene, parse_chart, layout_audit
from .office_embeds import (EMBED, capture, compact_field, embedded_scene, expand_summary, prepare,
                            reference, source_report, tool_fields)
from .office_conclusions import chart_evidence
from .office_review import pending_for, wait_for_review, writes
from .office_insights import analyze, find_text
from .office_slides import DESIGN, slide_order
from .productivity_tools import STRING, array, obj

MAYBE_TEXT = {"anyOf": [STRING, {"type": "null"}]}
CHANGE = obj(
    {"field": STRING, "before": MAYBE_TEXT, "value": MAYBE_TEXT},
    "field",
    "before",
    "value",
)
KIND = {"type": "string", "enum": list(EXTENSIONS)}
CATALOG = {
    "office_list": ("List native Office files in this workspace.", obj({})),
    "office_create": (
        "Create an editable local Office document, spreadsheet or presentation. "
        "Supply optional initial fields. Document P1, P2 (P1.style heading/paragraph/bullet/numbered/quote/header/footer/note/table). "
        "Use tab-separated cells and newline-separated rows for a document table. "
        "P1.format takes space-separated bold, italic, underline, left/center/right/both, optional font-yahei/font-song/font-kai and hp-24 (half-points, 16..144). Sheet A1, B2, T2.A1; "
        "Optional T1.chart JSON string: xRange/yRange and style column (text categories), line or scatter, or "
        '{"expression":"x^2","min":-5,"max":5,"title":"Parabola"}. '
        "Slides: S1 title, S1.body, S1.right (second column), S1.notes (private speaker notes), "
        "S1.layout content/cover/columns, S1.transition none/fade, S1.hidden true/false as strings. "
        "S1.table is a JSON string of rectangular text rows (1-8 rows, 1-6 columns, first row is the header). "
        "slideTheme paper/midnight/sage; slideOrder is a comma-separated sequence of stable slide IDs. "
        "Use fields only (never sections/slides), e.g. {\"P1\":\"Report\",\"P1.chart\":\"<embed>\"} or "
        "{\"S1\":\"Report\",\"S1.chart\":\"<embed>\"}. Use embed from office_read(chart='T1.chart').",
        obj(
            {
                "kind": KIND,
                "title": STRING,
                "fields": {"type": "object", "additionalProperties": STRING},
            },
            "kind",
            "title",
        ),
    ),
    "office_read": (
        "Read an Office file and version. For spreadsheets, charts lists editable chart fields. "
        "Pass chart='T1.chart' to inspect the actual expression, cell formulas, texts and XY points, "
        "chart-local positions, layout audit and visible CSS bounds. With chart, optional preview is a JSON "
        "chart spec string to check before applying. Alternatively, range='A1:B8' or 'T2.C1:D8' reads "
        "formulas, results, stats and a two-column chart recommendation. Or use query for exact editable "
        "text across paragraphs, slides/notes or non-formula cells. Avoid editing truncated hits. Page with offset. "
        "For chart-linked prose, read chart='P1.chart' or 'S1.chart' on each target. body_audit checks saved "
        "conclusions against current data. Use suggested_text for corrections. source_current=false means "
        "the saved chart is stale even when prose is correct. When asked to update, pass refresh_suggestion "
        "to office_apply on that target. Each document/slide needs its own refresh. "
        "One period cannot establish a trend. A negative level can still rise. Never infer targets.",
        obj({"id": STRING, "offset": {"type": "integer", "minimum": 0}, "chart": STRING,
             "range": STRING, "preview": STRING, "query": STRING}, "id"),
    ),
    "office_apply": (
        "After office_read, submit independent edits in suggestion mode in ONE call: "
        'suggestions maps each field to its new value, e.g. {"B7":"42","D8":"confirmed"}. '
        "Each field gets its own review and undo. Use changes instead for a single grouped edit or direct mode, "
        "with exact prior values (null if missing). For presentations use the stable slide IDs from office_read, "
        "e.g. S2.notes, S2.layout or slideOrder. Spreadsheet chart field Tn.chart takes a JSON string: "
        "use expression/min/max or equal-length xRange/yRange, plus title, xTitle, yTitle, style "
        "(column for categories, line/scatter for numeric X), color and labels. P1.chart or S1.chart "
        "accepts the embed string from office_read of a saved worksheet chart. Work waits for user review. "
        "review=accepted means already saved. Never ask to accept again, poll or resubmit. "
        "To refresh, read the source chart after acceptance, then submit suggestions mapping P1.chart or "
        "S1.chart to the new embed string. Do not copy snapshot data. For narrative updates include the "
        "corrected paragraph or slide body, preserving unrelated text. When asked to correct a short conclusion, "
        "pass summary_suggestion unchanged to propose replacing just that field with the checked summary. "
        "Do not edit when asked only to inspect.",
        obj(
            {
                "id": STRING,
                "version": {"type": "integer"},
                "suggestions": {"type": "object", "additionalProperties": MAYBE_TEXT,
                                "description": "Independent suggestions at the exact version just read. Use with id and version only."},
                "summary": obj({"field": STRING, "chart": STRING, "source_version": {"type": "integer"}},
                               "field", "chart", "source_version"),
                "changes": array(CHANGE),
                "label": STRING,
            },
            "id",
            "version",
        ),
    ),
    "office_export": (
        "Export a fresh Office Open XML copy to Office/Exports in the workspace.",
        obj({"id": STRING}, "id"),
    ),
}
OFFICE_WRITES = {"office_create", "office_apply", "office_export"}


def summary(d):
    return dict(
        id=d["id"],
        kind=d["kind"],
        title=d["fields"]["title"],
        version=d["version"],
        mode=d["mode"],
        pending=len(d["pending"]),
    )


def check_commentary(store, args, *, create=False):
    """Check only proposed prose, never duplicate or silently rewrite an existing paragraph."""
    if create:
        if args.get("kind") not in ("document", "presentation"):
            return
        edits = args.get("fields") or {}
        fields = {}
    else:
        if not str(args.get("id")).endswith((".kdoc", ".kslides")):
            return
        edits = writes(args)
        fields = store.load(args["id"])["fields"].copy()
    if not isinstance(edits, dict):
        return
    fields.update(edits)
    charts = [k for k, v in fields.items() if isinstance(k, str) and EMBED.fullmatch(k) and v]
    proposed = {k: v for k, v in edits.items() if isinstance(v, str) and not EMBED.fullmatch(k)}
    if not proposed or not charts or len(charts) > 32:
        return
    candidate = {"fields": {**proposed, **{k: fields[k] for k in charts}}}
    for key in charts:
        audit = source_report(store, candidate, key).get("body_audit", {})
        if audit.get("invalid_fields"):
            raise ValueError("尚未写入。正文结论与图表证据不符。" + "；".join(audit["issues"])
                             + "。" + audit["evidence"] + "。可用表述：" + audit["suggested_text"])


def sheet_scene(d, field, computed):
    if not CHART_FIELD.fullmatch(field) or field not in d["fields"]:
        raise ValueError("未找到此图表，请先读取表格查看 charts。")
    return chart_scene(field, parse_chart(d["fields"][field]), d["fields"], computed)


def preview(d, field, raw):
    if d["kind"] != "spreadsheet" or not isinstance(field, str) or not CHART_FIELD.fullmatch(field):
        raise ValueError("请选择工作表图表，如 T1.chart。")
    return chart_scene(field, parse_chart(raw), d["fields"], calculated(d["fields"]))


def review_chart(d, proposal, field):
    """Apply only this pending card to a temporary copy, including any accompanying cell edits."""
    item = next((p for p in d["pending"] if p["id"] == proposal), None)
    if not item or not (CHART_FIELD.fullmatch(field) or EMBED.fullmatch(field)):
        raise ValueError("图表建议已失效。")
    changes = item["changes"]
    if not any(e["field"] == field for e in changes) or any(
            d["fields"].get(e["field"]) != e["before"] for e in changes):
        raise ValueError("建议涉及的字段已变化，请重新读取。")

    def scene(fields):
        if field not in fields:
            return None
        if d["kind"] == "spreadsheet":
            return chart_scene(field, parse_chart(fields[field]), fields, calculated(fields))
        return embedded_scene(fields[field])

    projected = d["fields"].copy()
    apply_values(projected, changes)
    return {"before": scene(d["fields"]), "after": scene(projected)}


def measured_audit(view):
    if not isinstance(view, dict) or not isinstance(view.get("labels"), dict):
        return None
    x, y, w, h = view["chart"]
    labels = {k: (a - x, b - y, a + width - x, b + height - y)
              for k, (a, b, width, height) in view.pop("labels").items()}
    return dict(layout_audit(labels, w, h), method="VisFunc measured CSS label boxes")


def editor_state(d, chart_field="T1.chart"):
    computed = calculated(d["fields"]) if d["kind"] == "spreadsheet" else {}
    state = {
        **summary(d),
        "fields": d["fields"],
        "pending": d["pending"],
        "history": [
            {k: v for k, v in entry.items() if k != "changes"}
            for entry in reversed(d["history"])
        ],
        "computed": computed,
    }
    if d["kind"] == "spreadsheet" and chart_field in d["fields"] and CHART_FIELD.fullmatch(chart_field):
        state["chartScene"] = {"version": d["version"], **sheet_scene(d, chart_field, computed)}
    if d["kind"] == "presentation":
        state.update(slideOrder=slide_order(d["fields"]), slideDesign=DESIGN)
    if d["kind"] != "spreadsheet":
        state["embedded"] = {k: embedded_scene(v) for k, v in d["fields"].items() if EMBED.fullmatch(k)}
    return state


def _draft_response(doc, args, chart_field):
    """Send only changed fields for a confirmed save against the displayed version."""
    state = editor_state(doc, chart_field)
    latest = doc["history"][-1] if doc["history"] else None
    if (latest and doc["version"] == args["version"] + 1
            and latest["version"] == doc["version"] and latest["author"] == "user"
            and latest["changes"] == args["changes"]
            and all(edit["value"] is not None for edit in latest["changes"])):
        state["fields"] = {edit["field"]: edit["value"] for edit in latest["changes"]}
        state["baseVersion"] = args["version"]
    return state


class OfficeController(QObject):
    changed = Signal()
    inspectChart = Signal(str, str, int, str, int)
    editorReplied = Signal(str, str)

    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        self._view_lock = Lock()
        self._chart_view_active = False
        self._view_requests = {}
        self._editor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="revon-office")
        self._recent_cache = {}
        from .office_reader import ImportReader
        self._reader = ImportReader()

    def wait_review(self, root, doc_id, proposals, cancel):
        return wait_for_review(OfficeWorkspace(root), doc_id, proposals, cancel,
                               lambda: str(self.workspace()) == root)

    @Slot(result=bool)
    def canExpandProjection(self):
        from sysmon import available_commit_bytes
        # Resizing a high-DPI desktop temporarily keeps both sets of render
        # targets alive. Avoid another swap-chain allocation under pressure.
        available = available_commit_bytes()
        return available is None or available >= 1024 ** 3

    @Slot(bool)
    def setChartViewActive(self, active):
        with self._view_lock:
            self._chart_view_active = active
            if not active:
                for event, _ in self._view_requests.values():
                    event.set()

    @Slot(str, str)
    def finishChartView(self, token, raw):
        with self._view_lock:
            pending = self._view_requests.get(token)
            if pending and not pending[0].is_set():
                pending[1].append(raw)
                pending[0].set()

    def _viewport(self, doc, field, start):
        # Qt services WebEngine callbacks on the GUI thread. Never wait on it.
        if QThread.currentThread() == self.thread():
            return None
        token, event, reply = uuid4().hex, Event(), []
        with self._view_lock:
            if not self._chart_view_active:
                return None
            self._view_requests[token] = (event, reply)
        try:
            self.inspectChart.emit(token, doc["id"], doc["version"], field, start)
            event.wait(0.8)
            return json.loads(reply[0]) if reply else None
        finally:
            with self._view_lock:
                self._view_requests.pop(token, None)

    def shutdown(self):
        # Drain previously accepted saves. The worker never waits for a GUI callback.
        self._reader.closed.set()
        self._editor.shutdown(wait=True)
        self._reader.close()

    def _submit(self, token, operation, payload):
        # Resolve the workspace on the GUI thread, before a potential project switch.
        root = self.workspace()

        def dispatch():
            try:
                response = operation(root, payload, self._recent_cache)
            except Exception as exc:
                response = json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
            self.editorReplied.emit(token, response)

        self._editor.submit(dispatch)

    @Slot(str, str)
    def submitEditorRequest(self, token, payload):
        self._submit(token, self._editor_request, payload)

    def _editor_request(self, root, payload, recent_cache):
        args = json.loads(payload)
        if isinstance(args, dict) and args.get("action") in ("readPage", "closeReader"):
            return self._reader.request(root, args)
        return self._request(root, args, recent_cache)

    @Slot(str, QUrl)
    def submitImport(self, token, url):
        self._submit(token, self._read_selection, QUrl(url))

    def _read_selection(self, root, url, recent_cache):
        from .input_source import EditorCapacity
        self._reader.close()
        try:
            return self._import(root, url, recent_cache, allow_paging=True)
        except EditorCapacity:
            data = self._reader.open(root, Path(url.toLocalFile()))
            return json.dumps({"ok": True, "data": data}, ensure_ascii=False)

    @Slot(str, result=str)
    def request(self, payload):
        return self._request(self.workspace(), payload)

    @staticmethod
    def _request(root, payload, recent_cache=None):
        try:
            a = payload if isinstance(payload, dict) else json.loads(payload)
            store = OfficeWorkspace(root, recent_cache=recent_cache)
            action = a["action"]
            if action == "list":
                data = store.recent()
            elif action == "chartSources":
                data = store.recent(chart_sources=True)
            elif action == "find":
                d = store.load(a["id"])
                if a["version"] != d["version"]:
                    raise ValueError("文件已更改，请重新打开后查找。")
                data = find_text(d, a["query"], editor=True)
            elif action == "sourcePreview":
                data = embedded_scene(capture(store, a["ref"]))
            elif action == "reviewChart":
                d = store.load(a["id"])
                if a["version"] != d["version"]:
                    raise ValueError("文件已更新，请重新打开预览。")
                data = review_chart(d, a["proposal"], a["field"])
            elif action in ("analyze", "previewChart"):
                d = store.load(a["id"])
                if d["kind"] != "spreadsheet" or a["version"] != d["version"]:
                    raise ValueError("表格已更新，请重新选取区域。")
                if action == "analyze":
                    data = analyze(d["fields"], calculated(d["fields"]), a["range"])
                else:
                    data = preview(d, a["field"], a["spec"])
            elif action == "open":
                data = editor_state(store.load(a["id"]), a.get("chartField", "T1.chart"))
            elif action == "chart":
                d = store.load(a["id"])
                data = {"version": d["version"], **sheet_scene(d, a["field"], calculated(d["fields"]))}
            elif action == "create":
                data = editor_state(store.create(a["kind"], a["title"]))
            elif action == "export":
                data = str(export_file(store.root, store.load(a["id"])))
            elif action in ("apply", "mode", "accept", "reject", "undo", "arrange"):
                args = a.get("args", {})
                if action == "apply":
                    args = prepare(store, args)
                doc = store.change(a["id"], action, args)
                chart_field = a.get("chartField", "T1.chart")
                if action == "apply" and a.get("draft") is True:
                    data = _draft_response(doc, args, chart_field)
                else:
                    data = editor_state(doc, chart_field)
            else:
                raise ValueError("未知的办公操作。")
            return json.dumps({"ok": True, "data": data}, ensure_ascii=False)
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            RuntimeError,
            BadZipFile,
            ToolFailure,
        ) as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)

    @Slot(QUrl, result=str)
    def importSelected(self, url):
        return self._import(self.workspace(), url)

    @staticmethod
    def _import(root, url, recent_cache=None, *, allow_paging=False):
        from .input_source import EditorCapacity
        try:
            if not url.isLocalFile():
                raise ValueError("请选择本地文件。")
            p = Path(url.toLocalFile())
            size = p.stat().st_size
            kind, fields = import_file(p)
            d = OfficeWorkspace(root, recent_cache=recent_cache).create(
                kind, p.stem[:120] or "Office", fields
            )
            state = editor_state(d)
            state["importSummary"] = {
                "extension": p.suffix.lower(), "size": size,
                "tables": sum(v == "table" for k, v in fields.items() if k.endswith(".style")),
            }
            return json.dumps({"ok": True, "data": state}, ensure_ascii=False)
        except Exception as exc:
            if allow_paging and isinstance(exc, EditorCapacity):
                raise
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)

    def tools(self, workspace):
        return {
            "keystone_" + key: (
                {
                    "type": "function",
                    "function": {
                        "name": "keystone_" + key,
                        "description": description,
                        "parameters": schema,
                    },
                },
                ("office", key, str(workspace)),
            )
            for key, (description, schema) in CATALOG.items()
        }

    def call(self, key, workspace, args, cancel):
        try:
            if str(self.workspace()) != str(workspace) or cancel.is_set():
                raise ValueError("办公工作区已切换或操作已取消。")
            store = OfficeWorkspace(workspace)
            if key == "office_list":
                data = store.recent()
            elif key == "office_create":
                if set(args) - {"kind", "title", "fields"}:
                    raise ValueError("尚未创建文件。只传 kind、title 和 fields。段落标题用 fields.P1，"
                                     "页标题用 fields.S1，正文用 P2 或 S1.body，图表用 P1.chart 或 S1.chart。")
                args = prepare(store, tool_fields(store, args))
                check_commentary(store, args, create=True)
                data = summary(
                    store.create(args["kind"], args["title"], args.get("fields"), "ai")
                )
            elif key == "office_read":
                d = store.read_for_tool(args["id"])
                start = args.get("offset", 0)
                if type(start) is not int or start < 0:
                    raise ValueError("页偏移无效。")
                if "preview" in args and "chart" not in args:
                    raise ValueError("预览需要指定图表字段。")
                if "query" in args:
                    if "chart" in args or "range" in args:
                        raise ValueError("查找文字时请单独使用 query。")
                    data = {**summary(d), **find_text(d, args["query"], start)}
                elif "range" in args:
                    if "chart" in args or d["kind"] != "spreadsheet":
                        raise ValueError("请单独指定表格区域或图表。")
                    data = {**summary(d), **analyze(d["fields"], calculated(d["fields"]), args["range"], start)}
                elif "chart" in args:
                    field = args["chart"]
                    live = d["kind"] == "spreadsheet" and "preview" not in args
                    if "preview" in args:
                        scene = preview(d, field, args["preview"])
                        scene["preview"] = True
                    elif live:
                        computed = calculated(d["fields"])
                        scene = sheet_scene(d, field, computed)
                        scene["embed"] = json.dumps(reference(d, field), separators=(",", ":"))
                        facts = chart_evidence(field, parse_chart(d["fields"][field]), d["fields"], computed)
                        if facts:
                            scene["suggested_text"] = facts["summary"]
                            scene["comparable_periods"] = facts["periods"]
                    elif isinstance(field, str) and EMBED.fullmatch(field) and field in d["fields"]:
                        scene = dict(embedded_scene(d["fields"][field]), field=field)
                        scene.update(source_report(store, d, field))
                    else:
                        raise ValueError("未找到嵌入图表。")
                    points = scene.pop("points")
                    page = points[start:start + 12]
                    labels = {"v" + p["id"][1:] for p in page}
                    labels.update("cat" + p["id"][1:] for p in page)
                    scene["texts"] = [t for t in scene["texts"] if not t["id"].startswith(("v", "cat")) or t["id"] in labels]
                    view = self._viewport(d, field, min(start, len(points))) if live else None
                    data = {**summary(d), **scene, "points": page, "point_count": len(points),
                            "next_offset": start + 12 if start + 12 < len(points) else None,
                            "coordinates": "cx/cy: chart viewBox, top-left origin; viewport: measured CSS pixels "
                                           "relative to Office editor, null when current layout unavailable.",
                            "viewport": view, "measured_audit": measured_audit(view)}
                else:
                    pairs = list(d["fields"].items())
                    data = {**summary(d), "fields": {k: compact_field(k, v) for k, v in pairs[start:start + 80]},
                            "next_offset": start + 80 if start + 80 < len(pairs) else None}
                    data["charts"] = [k for k in d["fields"] if k.endswith(".chart")]
                    if d["kind"] == "presentation":
                        data["slideOrder"] = slide_order(d["fields"])
            elif key == "office_apply":
                if "summary" in args:
                    args = expand_summary(store, args)
                args = prepare(store, tool_fields(store, args))
                check_commentary(store, args)
                d = store.change(args["id"], "apply", args, "ai", cancel)
                data = summary(d)
                if d["kind"] != "spreadsheet":
                    data["linked_fields"] = {k: compact_field(k, v) for k, v in d["fields"].items()
                                             if EMBED.fullmatch(k) and "source" in json.loads(v)}
                proposals = pending_for(d, args)
                if proposals:
                    data["awaiting_review"] = proposals
            elif key == "office_export":
                data = {"path": str(export_file(workspace, store.load(args["id"])))}
            else:
                raise ValueError("未知的办公工具。")
            if key in OFFICE_WRITES:
                self.changed.emit()
            return {
                "ok": True,
                "content": json.dumps(data, ensure_ascii=False),
                "meta": {"execution_state": "completed"},
            }
        except (
            KeyError,
            TypeError,
            ValueError,
            OSError,
            RuntimeError,
            BadZipFile,
            ToolFailure,
        ) as exc:
            error = str(exc)
            if key == "office_read":
                error += " 可用 office_list 获取完整文件编号，再重新读取。"
            state = "unknown"
            if key not in OFFICE_WRITES or isinstance(exc, (KeyError, TypeError, ValueError, FileNotFoundError)):
                state = "not_started"
            if isinstance(exc, ToolFailure):
                state = exc.state
            return {"ok": False, "error": error, "meta": {"execution_state": state}}

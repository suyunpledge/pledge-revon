"""Cross-editor operating contract, including the same calls Work sends."""
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from zipfile import ZipFile

from openpyxl import load_workbook

from .office_charts import chart_scene, parse_chart
from .office_controller import OfficeController, measured_audit
from .office_embeds import embedded_scene
from .office_formats import import_file
from .office_insights import analyze
from .office_workspace import OfficeWorkspace


COLUMN = json.dumps(dict(style="column", title="净增量", xTitle="区域", labels=True,
                         yTitle="总计", xRange="A2:A4", yRange="B2:B4", color="#287F79"))
DATA = {"A1": "区域", "B1": "净增量", "A2": "华北", "B2": "=B4+10", "A3": "西南", "B3": "-3",
        "A4": "002", "B4": "0"}


class OfficeInsightsTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = OfficeWorkspace(self.root)
        self.controller = OfficeController(lambda: self.root)

    def tool(self, operation, **args):
        response = self.controller.call("office_" + operation, self.root, args, Event())
        self.assertTrue(response["ok"], response)
        return json.loads(response["content"])

    def create(self, kind, fields):
        return self.tool("create", kind=kind, title="区域", fields=fields)["id"]

    def test_recommend_preview_and_readback_are_versioned_and_read_only(self):
        fields = {"T2." + k: v for k, v in DATA.items()}
        fields["T2.A5"], fields["T2.B5"] = "华南", "=1/0"
        key = self.create("spreadsheet", fields)
        raw = self.store.location(key).read_bytes()
        result = self.tool("read", id=key, range="T2.A1:B5")
        stats, rec = result["stats"], result["recommendation"]
        self.assertEqual((stats["sum"], stats["average"], stats["error_cells"]), (7, 7/3, ["T2.B5"]))
        self.assertEqual((rec["field"], rec["skipped"]), ("T2.chart", 1))
        spec = json.loads(rec["value"])
        self.assertEqual((spec["style"], spec["title"], spec["xRange"]), ("column", "净增量", "A2:A5"))
        scene = self.tool("read", id=key, chart=rec["field"], preview=rec["value"])
        self.assertNotIn("embed", scene)
        self.assertTrue(scene["preview"])
        self.assertEqual(scene["audit"]["missing"], ["p3"])
        positive, negative, zero, _ = scene["points"]
        self.assertEqual((positive["yFormula"], positive["y"], positive["category"]), ("=B4+10", 10, "华北"))
        self.assertLess(positive["cy"], scene["zeroY"])
        self.assertGreater(negative["cy"], scene["zeroY"])
        self.assertEqual(zero["bar"][3], 0)
        self.assertEqual(self.store.location(key).read_bytes(), raw)
        self.tool("apply", id=key, version=1, suggestions={rec["field"]: rec["value"]})
        self.assertEqual(self.tool("read", id=key)["charts"], [])
        item = self.store.load(key)["pending"][0]
        self.store.change(key, "accept", {"id": item["id"]})
        self.assertEqual(self.tool("read", id=key, chart="T2.chart")["points"], scene["points"])

    def test_numeric_types_pagination_and_bounds(self):
        data = dict(A1="1", A2="2", B1="8", B2="4")
        for number, style in (("2", "line"), ("1", "scatter"), ("五月", "column")):
            result = analyze(dict(data, A2=number), {}, "A1:B2")
            self.assertEqual(json.loads(result["recommendation"]["value"])["style"], style)
        self.assertNotIn("recommendation", analyze({}, {}, "A1:B3"))
        self.assertEqual(analyze(data, {}, "A1:B21")["next_offset"], 40)
        self.assertEqual(analyze(data, {}, "A1:B21", 40)["cells"][0]["field"], "A21")
        for bad in ["A2:B1", "A1:ZZ9999", "T0.B1:C2", "A0:B3", "A1:B3:A4"]:
            with self.assertRaises(ValueError):
                analyze({}, {}, bad)
        with self.assertRaises(ValueError):
            parse_chart('{"style":"column","expression":"x"}')

    def test_review_previews_only_this_batch_without_mutating_and_rejects_stale(self):
        key = self.create("spreadsheet", DATA)
        self.tool("apply", id=key, version=1, changes=[
            {"field": "T1.chart", "value": COLUMN, "before": None},
            {"field": "B4", "before": "0", "value": "7"}])
        d = self.store.load(key)
        args = json.dumps(dict(action="reviewChart", id=key, version=d["version"],
                               proposal=d["pending"][0]["id"], field="T1.chart"))
        read = json.loads(self.controller.request(args))["data"]
        self.assertIsNone(read["before"])
        self.assertEqual(read["after"]["points"][0]["y"], 17)
        self.assertEqual(d, self.store.load(key))
        self.store.change(key, "reject", {"id": d["pending"][0]["id"]})
        self.assertFalse(json.loads(self.controller.request(args))["ok"])
        self.assertNotIn("T1.chart", self.store.load(key)["fields"])

    def test_dense_labels_and_measured_overlap(self):
        spec = dict(style="column", labels=True, xRange="A1:A100", yRange="B1:B100")
        fields = {k + str(i): v for i in range(1, 101) for k, v in (("A", "地区" + str(i)), ("B", "12345"))}
        scene = chart_scene("T1.chart", spec, fields, {})
        self.assertEqual(scene["audit"]["plotted"], 100)
        self.assertGreater(scene["audit"]["suppressed"], 0)
        self.assertEqual(scene["audit"]["issue_count"], 0)
        self.assertIsNone(measured_audit(None))
        audit = measured_audit({"chart": [10, 20, 100, 50],
                                "labels": {"a": [15, 24, 25, 10], "b": [20, 28, 32, 12], "c": [88, 55, 30, 8]}})
        self.assertEqual((audit["overlaps"], audit["clipped"]), ([["a", "b"]], ["c"]))

    def test_snapshot_explicit_refresh_stale_reference_duplicate_review_and_undo(self):
        src = self.create("spreadsheet", {**DATA, "T1.chart": COLUMN, "D1": "不应复制"})
        ref = self.tool("read", id=src, chart="T1.chart")["embed"]
        target = self.create("document", {"P1": "报告"})
        request = dict(id=target, version=1, suggestions={"P1.chart": ref})
        for _ in range(2):
            self.assertEqual(self.tool("apply", **request)["pending"], 1)
        pending = self.store.load(target)["pending"][0]
        self.assertNotIn("不应复制", pending["changes"][0]["value"])
        self.store.change(src, "apply", dict(version=1, changes=[dict(field="B4", before="0", value="5")]))
        doc = self.store.change(target, "accept", {"id": pending["id"]})
        self.assertEqual(self.tool("read", id=target, chart="P1.chart")["points"][0]["y"], 10)
        for bad in [ref, doc["fields"]["P1.chart"], '{"source":"../other.ksheet"}']:
            result = self.controller.call("office_apply", self.root, dict(id=target, version=doc["version"],
                                          suggestions={"P1.chart": bad}), Event())
            self.assertFalse(result["ok"])
        updated = self.tool("read", id=src, chart="T1.chart")["embed"]
        self.tool("apply", id=target, version=doc["version"], suggestions={"P1.chart": updated})
        item = self.store.load(target)["pending"][0]
        self.store.change(target, "accept", {"id": item["id"]})
        self.assertEqual(self.tool("read", id=target, chart="P1.chart")["points"][0]["y"], 15)
        self.store.change(target, "undo", {"author": "ai"})
        self.assertEqual(self.tool("read", id=target, chart="P1.chart")["points"][0]["y"], 10)

    def test_native_excel_word_and_powerpoint_round_trip(self):
        src = self.create("spreadsheet", {**DATA, "T1.chart": COLUMN})
        ref = self.tool("read", id=src, chart="T1.chart")["embed"]
        path = Path(self.tool("export", id=src)["path"])
        book = load_workbook(path)
        self.assertEqual(book.active["A4"].value, "002")
        self.assertEqual(book.active["B2"].value, "=B4+10")
        series = book.active._charts[0].series[0]
        self.assertIn("$A$2:$A$4", series.cat.strRef.f)
        self.assertEqual([p.v for p in series.cat.strRef.strCache.pt], ["华北", "西南", "002"])
        self.assertEqual([p.v for p in series.val.numRef.numCache.pt], [10, -3, 0])
        book.close()
        self.assertEqual(json.loads(import_file(path)[1]["T1.chart"])["style"], "column")
        for kind, key, prefix in (("document", "P1", "word"), ("presentation", "S1", "ppt")):
            target = self.create(kind, {key: "报告", key + ".chart": ref})
            path = Path(self.tool("export", id=target)["path"])
            with ZipFile(path) as z:
                self.assertIn(b"barChart", z.read(prefix + "/charts/chart1.xml"))
                files = [p for p in z.namelist() if p.startswith(prefix + "/embeddings/") and p.endswith(".xlsx")]
                self.assertEqual(len(files), 1)
                data = load_workbook(BytesIO(z.read(files[0])))
                self.assertEqual([data.active[k].value for k in ("A2", "B2", "A4")], ["华北", 10, "002"])
                data.close()
            imported, fields = import_file(path)
            self.assertEqual((imported, fields[key]), (kind, "报告"))
            scene = embedded_scene(fields[key + ".chart"])
            self.assertIsNone(scene["source"])
            self.assertEqual(scene["spec"]["style"], "column")
            self.assertEqual([p["y"] for p in scene["points"]], [10, -3, 0])

    def test_find_excludes_formulas_titles_and_design_and_limits_context(self):
        src = self.create("spreadsheet", {**DATA, "T1.chart": COLUMN})
        self.assertEqual(self.tool("read", id=src, query="区域")["matches"], 1)
        self.assertEqual(self.tool("read", id=src, query="B4")["matches"], 0)
        doc = self.create("document", {f"P{i}": "区域区域" for i in range(1, 23)})
        page = self.tool("read", id=doc, query="区域")
        self.assertEqual((page["matches"], page["next_offset"]), (44, 20))
        self.assertEqual(len(self.tool("read", id=doc, query="区域", offset=20)["hits"]), 2)
        self.assertNotIn("keys", page)
        slide = self.create("presentation", {"S1.notes": "x"*600 + "区域", "S1.layout": "columns"})
        self.assertTrue(self.tool("read", id=slide, query="区域")["hits"][0]["truncated"])
        self.assertFalse(self.tool("read", id=slide, query="columns")["hits"])

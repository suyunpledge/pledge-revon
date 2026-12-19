"""Reproduce an unsupported Work conclusion independently of the model's final reply."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest

from revon_client import ChatMessage, CompletionResult
from .conversation import run

from .office_conclusions import audit_body, chart_evidence
from .office_controller import OfficeController
from .office_embeds import capture, reference
from .office_formats import calculated
from .office_review import OfficeTurn
from .office_workspace import OfficeWorkspace
from .work_acceptance import conditions

BAD = "各区域净增订单保持平稳增长，整体表现符合预期。"
SINGLE = {"A1": "区域", "A2": "华东", "A3": "西南", "B1": "净增订单", "B2": "=84*2", "B3": "-16"}
SERIES = {**SINGLE, "B1": "一季度净增订单", "C1": "二季度净增订单", "D1": "三季度净增订单",
          "B2": "148", "B3": "-36", "C2": "158", "C3": "=B3+10", "D2": "=C2+10", "D3": "-16"}


def spec(y):
    return dict(style="column", xRange="A2:A3", yRange=f"{y}2:{y}3")


def evidence(fields, y="D"):
    return chart_evidence("T1.chart", spec(y), fields, calculated(fields))


def check(text, facts):
    return audit_body({"fields": {"P2": text}}, "P1.chart", facts)


class ConclusionTests(unittest.TestCase):
    def test_negative_and_missing_history_are_distinct(self):
        facts = evidence(SINGLE, "B")
        self.assertEqual(facts["negative"], ["西南"])
        self.assertEqual(facts["values"]["华东"], 168)
        audit = check(BAD, facts)
        self.assertFalse(audit["verified"])
        self.assertEqual(len(audit["issues"]), 2)
        self.assertIn("西南 -16", audit["evidence"])
        self.assertTrue(check(audit["suggested_text"], facts)["verified"])
        for text in ("华东 168，西南 16", "西南本期实际净增数为 -8", "西南 -16，全部为正",
                     "没有历史数据但各区域持续增长", "华东168。整体表现符合预期。", "一季度订单情况"):
            with self.subTest(text=text):
                self.assertFalse(check(text, facts)["verified"])
        for text in ("西南本期净增 -16，无法判断增长趋势。", "西南净减16，缺少历史数据。",
                     "西南为负，尚不足以判断平稳增长。"):
            self.assertTrue(check(text, facts)["verified"], text)

    def test_steady_negative_history_and_reversal(self):
        facts = evidence(SERIES)
        phrase = "各区域净增订单保持平稳增长。西南本期净增 -16。"
        result = check(phrase, facts)
        self.assertTrue(result["verified"], result)
        self.assertIn("-36→-26→-16", result["evidence"])
        self.assertFalse(check(BAD, facts)["verified"])
        changed = evidence({**SERIES, "D3": "-46"})
        self.assertFalse(check(phrase, changed)["verified"])
        self.assertFalse(check("西南 -46，各区域净增订单保持平稳增长", changed)["verified"])
        self.assertTrue(check(changed["summary"], changed)["verified"])
        self.assertTrue(check("西南本期净增 -46，较上期减少20", changed)["verified"])
        self.assertFalse(check("西南本期净增 -46，较上期增加20", changed)["verified"])
        self.assertFalse(check("西南本期净增 -46，较上期减少40", changed)["verified"])

    def test_no_growth_credit_for_mismatched_or_incomplete_history(self):
        for patch in ({"C1": "二季度销售额"}, {"C1": "一季度净增订单"}, {"C3": ""},
                      {"C3": "=1/0"}, {"B1": "预算"}, {"D2": "174"}, {"B3": "-10"}):
            with self.subTest(patch=patch):
                facts = evidence({**SERIES, **patch})
                self.assertFalse(check("各区域平稳增长", facts)["verified"])
        for patch in ({"A2": "西南"}, {"D3": ""}, {"D2": "=1/0"}):
            self.assertIsNone(evidence({**SERIES, **patch}))

    def test_slide_scope_and_no_unrelated_text_credit(self):
        doc = {"fields": {"S1": "订单", "S2.body": BAD, "S1.body": "西南 -16"}}
        facts = evidence(SINGLE, "B")
        self.assertTrue(audit_body(doc, "S1.chart", facts)["verified"])
        self.assertFalse(audit_body(doc, "S2.chart", facts)["verified"])
        for task in ("写一段正文", "帮我分析表格，直接告诉我结论", "根据文章正文制作一个表格",
                     "翻译内置 Office 文件 x.kdoc 的正文", "将图表插入文档，无需正文"):
            self.assertEqual(conditions(task, False), [], task)
        self.assertEqual(conditions("更新文档和演示中的图表与正文", False)[0]["targets"],
                         ["document", "presentation"])


class SavedConclusionTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.store = OfficeWorkspace(self.root)
        self.ui = OfficeController(lambda: self.root)
        self.sheet = self.store.create("spreadsheet", "区域", {**SINGLE, "T1.chart": json.dumps(spec("B"))})
        self.ref = json.dumps(reference(self.sheet, "T1.chart"))
        self.doc = self.store.create("document", "报告", {"P1": "概览", "P2": BAD,
                                      "P1.chart": capture(self.store, self.ref)})
        self.id = self.doc["id"]
        self.turn = OfficeTurn()
        self.turn.targets[self.id, "P1.chart"] = json.loads(self.ref)

    def call(self, name, args):
        return self.ui.call(name.removeprefix("keystone_"), self.root, args, Event())

    def report(self):
        return self.turn.proof(self.call, {"document"}, True)

    def correct(self, version, suggestions):
        r = self.call("office_apply", dict(id=self.id, version=version, suggestions=suggestions))
        self.assertTrue(r["ok"], r)
        for card in self.store.load(self.id)["pending"]:
            self.store.change(self.id, "accept", {"id": card["id"]})

    def test_refuse_false_suggestion_or_new_document_before_any_write(self):
        for name, args in (("office_apply", dict(id=self.id, version=1, suggestions={"P2": "各区域均稳定增长"})),
                           ("office_create", dict(kind="document", title="报告", fields={"P1.chart": self.ref, "P2": BAD}))):
            result = self.call(name, args)
            self.assertFalse(result["ok"])
            self.assertEqual(result["meta"]["execution_state"], "not_started")
            self.assertIn("西南 -16", result["error"])
        self.assertEqual(self.doc, self.store.load(self.id))
        self.assertEqual(len(self.store.recent()), 2)

    def test_prose_and_chart_are_independently_revalidated(self):
        first = self.report()
        self.assertTrue(first["office_link"][0])
        self.assertIn("一期", first["office_body"][1])
        self.assertEqual(self.turn.body_repairs, [dict(id=self.id, version=1,
            summary=dict(chart="P1.chart", field="P2", source_version=1))])
        self.correct(1, {"P2": "西南本期净增 -16，不能判断增长趋势。"})
        self.assertTrue(self.report()["office_body"][0])
        self.assertFalse(self.turn.body_repairs)
        changed = self.store.change(self.sheet["id"], "apply", {"version": 1, "changes": [
            {"field": "B3", "before": "-16", "value": "-8"}]})
        self.assertFalse(self.report()["office_link"][0])
        self.assertFalse(self.report()["office_body"][0])
        ref = reference(changed, "T1.chart")
        self.correct(3, {"P1.chart": json.dumps(ref)})
        self.turn.targets[self.id, "P1.chart"] = ref
        self.assertTrue(self.report()["office_link"][0])
        self.assertIn("-8", self.report()["office_body"][1])
        self.correct(5, {"P2": "西南本期净增 -8，不能判断增长趋势。"})
        self.assertTrue(self.report()["office_body"][0])
        self.store.change(self.id, "undo", {"author": "ai"})
        self.assertFalse(self.report()["office_body"][0])

    def test_refresh_only_the_missing_chart_after_prose_was_fixed(self):
        changed = self.store.change(self.sheet["id"], "apply", {"version": 1, "changes": [
            {"field": "B3", "before": "-16", "value": "-8"}]})
        self.correct(1, {"P2": "西南本期净增 -8，不能判断增长趋势。"})
        report = self.report()
        self.assertTrue(report["office_body"][0])
        self.assertFalse(report["office_link"][0])
        args = self.turn.refresh[self.id]
        self.assertEqual(args["version"], 3)
        self.assertEqual(list(args["suggestions"]), ["P1.chart"])
        ref = reference(changed, "T1.chart")
        self.assertEqual(json.loads(args["suggestions"]["P1.chart"]), ref)
        self.correct(args["version"], args["suggestions"])
        self.turn.targets[self.id, "P1.chart"] = ref
        self.assertTrue(self.report()["office_link"][0])
        self.assertFalse(self.turn.refresh)
        self.assertEqual(len(self.store.load(self.id)["history"]), 2)

    def test_proposed_prose_checks_the_live_sheet_before_refreshing_a_stale_chart(self):
        self.store.change(self.sheet["id"], "apply", {"version": 1, "changes": [
            {"field": "B3", "before": "-16", "value": "-8"}]})
        for text in ("西南本期净增 -16", "西南本期净增 -8，呈下降趋势"):
            result = self.call("office_apply", dict(id=self.id, version=1, suggestions={"P2": text}))
            self.assertFalse(result["ok"])
            self.assertIn("西南 -8", result["error"])
            self.assertEqual(self.store.load(self.id), self.doc)
        self.correct(1, {"P2": "西南本期净增 -8，无法判断趋势。"})
        report = self.report()
        self.assertTrue(report["office_body"][0])
        self.assertFalse(report["office_link"][0])

    def test_read_only_failure_is_reported_even_if_model_claims_success(self):
        owner = self
        requests = []

        class Model:
            def list_tools(self, **kw):
                return []

            def stream_chat(self, messages, **kw):
                requests.append(messages)
                if len(requests) == 1:
                    return CompletionResult("", tool_calls=[dict(id="read", type="function", function=dict(
                        name="keystone_office_read", arguments=json.dumps(dict(id=owner.id))))])
                return CompletionResult("各区域平稳增长，核验通过。")

        def dispatch(target, args, cancel):
            self.assertEqual(target[1], "office_read")
            return self.call(target[1], args)

        result = run(Model(), [ChatMessage("user", "只读核验文档的图表和正文结论")],
                     model="step-3.7-flash", effort=None, cancel=Event(), authorize=lambda *_: None,
                     checkpoint=lambda *_: None, chunk=lambda *_: None, status=lambda *_: None,
                     next_round=lambda: None, step_plan=True, mcp=(self.ui.tools(self.root), dispatch),
                     workspace=str(self.root))
        self.assertEqual(len(requests), 3)
        self.assertEqual(json.loads(requests[-1][-1].content.split("\n")[-1]),
                         [dict(id=self.id, version=1, summary=dict(chart="P1.chart", field="P2", source_version=1))])
        self.assertNotIn("核验通过", result.text)
        self.assertIn("只有一期", result.text)
        self.assertEqual(self.store.load(self.id), self.doc)

    def test_summary_suggestion_is_approved_once_and_bound_to_both_versions(self):
        self.report()
        old, = self.turn.body_repairs
        self.store.change(self.sheet["id"], "apply", {"version": 1, "changes": [
            {"field": "B3", "before": "-16", "value": "-8"}]})
        self.assertFalse(self.call("office_apply", old)["ok"])
        self.report()
        args, = self.turn.body_repairs
        for invalid in ({**args, "version": 2}, {**args, "changes": []},
                        {**args, "summary": {**args["summary"], "field": "P1"}}):
            self.assertFalse(self.call("office_apply", invalid)["ok"])
        self.assertEqual(self.store.load(self.id), self.doc)
        submitted = self.call("office_apply", args)
        self.assertTrue(submitted["ok"], submitted)
        pending = self.store.load(self.id)
        card, = pending["pending"]
        self.assertEqual(self.doc["fields"], pending["fields"])
        self.assertEqual(json.loads(submitted["content"])["awaiting_review"], {card["id"]: ["P2"]})
        self.assertFalse(self.call("office_apply", args)["ok"])
        self.store.change(self.id, "accept", {"id": card["id"]})
        self.assertIn("西南 -8", self.report()["office_body"][0])
        self.assertNotIn("请审核", self.turn.checked_reply("各区域呈下降趋势，请审核"))
        self.assertFalse(self.call("office_apply", args)["ok"])

    def test_reconcile_negative_levels_with_positive_changes_in_the_final_reply(self):
        sheet = self.store.create("spreadsheet", "季度", {**SERIES, "T1.chart": json.dumps(spec("D"))})
        ref = reference(sheet, "T1.chart")
        doc = self.store.create("document", "季度汇报", {"P2": "各区域平稳增长。西南净增 -16。",
            "P1.chart": capture(self.store, json.dumps(ref))})
        self.turn.targets = {(doc["id"], "P1.chart"): ref}
        self.assertTrue(self.report()["office_body"][0])
        reply = self.turn.checked_reply("西南为负增长，不符合各区域平稳增长。")
        self.assertIn("-36→-26→-16", reply)
        self.assertIn("较上期增加 10", reply)
        self.assertNotIn("负增长", reply)
        self.assertEqual(self.turn.checked_reply("其他问题"), "其他问题")
        self.assertEqual(self.store.load(doc["id"]), doc)

    def test_model_that_omits_refresh_gets_one_versioned_repair_then_fresh_checks(self):
        self.store.change(self.sheet["id"], "apply", {"version": 1, "changes": [
            {"field": "B3", "before": "-16", "value": "-8"}]})
        owner = self
        requests, applied = [], []

        class Model:
            def list_tools(self, **kw):
                return []

            def stream_chat(self, messages, **kw):
                requests.append(messages)
                if len(requests) == 1:
                    args = dict(id=owner.id, version=1, suggestions={"P2": "西南净增 -8。"})
                elif len(requests) == 3:
                    hint = messages[-1].content
                    args, = json.loads(hint.split("\n")[-1])
                    owner.assertEqual(args["version"], 3)
                    owner.assertEqual(list(args["suggestions"]), ["P1.chart"])
                else:
                    return CompletionResult("已完成")
                return CompletionResult("", tool_calls=[dict(id=f"call_{len(requests)}", type="function",
                    function=dict(name="keystone_office_apply", arguments=json.dumps(args)))])

        def dispatch(target, args, cancel):
            if target[1] == "office_apply":
                applied.extend(args["suggestions"])
            return self.call(target[1], args)

        def review(root, doc_id, proposals, cancel):
            for card in proposals:
                self.store.change(doc_id, "accept", {"id": card})
            return self.ui.wait_review(root, doc_id, proposals, cancel)

        messages = [ChatMessage("user", "根据源表更新文档的正文和图表")]
        result = run(Model(), messages, model="step-3.7-flash", effort=None, cancel=Event(),
                     authorize=lambda *_: None, checkpoint=lambda *_: None, chunk=lambda *_: None,
                     status=lambda *_: None, next_round=lambda: None, step_plan=True,
                     mcp=(self.ui.tools(self.root), dispatch), office_review=review, workspace=str(self.root))
        self.assertEqual(len(requests), 4)
        self.assertEqual(applied, ["P2", "P1.chart"])
        self.assertEqual(result.text.count("已验证"), 2)
        self.assertEqual(len(self.store.load(self.id)["history"]), 2)

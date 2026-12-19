"""Review and link receipts for one Work turn. Never send a model request to poll a card."""
import json
import re

from revon_client import GenerationCancelled
from .office_embeds import EMBED

READ = "keystone_office_read"
APPLY = "keystone_office_apply"
CREATE = "keystone_office_create"


def writes(args):
    if "changes" in args:
        return {e["field"]: e["value"] for e in args["changes"] if e["before"] != e["value"]}
    return args.get("suggestions") or args.get("fields") or {}


def pending_for(doc, args):
    if doc["mode"] != "suggest":
        return {}
    values = writes(args)
    pending = {}
    for card in doc["pending"]:
        edits = card["changes"]
        if "changes" in args and edits != [e for e in args["changes"] if e["before"] != e["value"]]:
            continue
        if "suggestions" in args and len(edits) != 1:
            continue
        if all(e["field"] in values and values[e["field"]] == e["value"] for e in edits):
            pending[card["id"]] = [e["field"] for e in edits]
    return pending


def wait_for_review(store, doc_id, proposals, cancel, active):
    """Worker only. Stat the atomic replacement, including edits by a second window."""
    path = store.location(doc_id)
    last = None
    while not cancel.is_set():
        if not active():
            raise ValueError("办公工作区已切换。")
        stat = path.stat()
        stamp = stat.st_ino, stat.st_mtime_ns, stat.st_size
        if stamp != last:
            last = stamp
            doc = store.load(doc_id)
            pending = {p["id"] for p in doc["pending"]} & proposals
            accepted = {h["proposal"] for h in doc["history"]
                        if h.get("proposal") in proposals and not h.get("undone") and h["author"] == "ai"
                        and all(doc["fields"].get(e["field"]) == e["value"] for e in h["changes"])}
            if proposals - pending - accepted:
                raise ValueError("有建议被拒绝、撤销或内容已变化，未自动重提。")
            if not pending:
                return dict(version=doc["version"], pending=len(doc["pending"]))
        cancel.wait(0.25)
    raise GenerationCancelled("已停止等待办公审核")


def required_kinds(text):
    kinds = []
    if re.search(r"文档|报告|简报|word\b|\bdoc(?:ument)?\b", text, re.I):
        kinds.append("document")
    if re.search(r"演示|幻灯片|pptx?\b|powerpoint|slides?\b|presentation", text, re.I):
        kinds.append("presentation")
    return kinds


class OfficeTurn:
    """Record only successful native operations since the current user request."""

    def __init__(self):
        self.created = {}
        self.submitted = {}
        self.pending = {}
        self.targets = {}
        self.sources = set()

    def reuse(self, name, args):
        if name == CREATE:
            prior = self.created.get((str(args.get("kind")), str(args.get("title"))))
        elif name == APPLY:
            prior = self.submitted.get(json.dumps(args, sort_keys=True))
        else:
            return
        if prior:
            info = json.loads(prior["content"])
            if info.pop("awaiting_review", None):
                info = {"id": info["id"], "duplicate_of_batch": True}
            return {**prior, "content": json.dumps(info, ensure_ascii=False),
                    "meta": {**prior["meta"], "reused": True,
                    "notice": "本轮已有该文件或同一提交，未再次写入。修改请使用原文件编号。"}}

    def record(self, name, args, result, message):
        if result.get("meta", {}).get("reused"):
            return
        data = json.loads(result["content"])
        doc_id = data["id"]
        if name == CREATE:
            self.created[(data["kind"], data["title"])] = result
        if name == APPLY:
            key = json.dumps(args, sort_keys=True)
            self.submitted[key] = result
            if data.get("awaiting_review"):
                self.pending.setdefault(doc_id, []).append((message, data, key))
        if name == READ:
            field = args.get("chart")
            if not field or "preview" in args:
                return
            if data.get("embed"):
                self.sources.add((doc_id, field))
            if EMBED.fullmatch(field):
                self.targets.setdefault((doc_id, field), data.get("source"))
        else:
            fields = (args.get("fields") or {}) if name == CREATE else writes(args)
            for field, value in fields.items():
                if EMBED.fullmatch(field):
                    if value:
                        self.targets[doc_id, field] = json.loads(value)
                    else:
                        self.targets.pop((doc_id, field), None)

    def restore(self, messages):
        # Re-open only a stopped turn. A saved reference is never proof of a current link.
        calls = {}
        for m in messages:
            if m.role == "assistant":
                calls = {c["id"]: c["function"] for c in m.tool_calls or []}
            if m.role != "tool" or m.tool_call_id not in calls:
                continue
            call = calls[m.tool_call_id]
            if call["name"] not in (CREATE, APPLY, READ):
                continue
            try:
                result = json.loads(m.content)
                if result["ok"] and result["meta"]["execution_state"] == "completed":
                    self.record(call["name"], json.loads(call["arguments"]), result, m)
            except (KeyError, ValueError, TypeError, AttributeError):
                continue

    def resolve(self, review, status):
        for doc_id, batch in self.pending.items():
            ids = {p for _, data, _ in batch for p in data["awaiting_review"]}
            status(f"等待审核 · 请在办公面板处理《{batch[0][1]['title']}》的 {len(ids)} 条建议")
            saved = review(doc_id, ids)
            for message, data, key in batch:
                receipt = json.loads(message.content)
                fields = data.pop("awaiting_review")
                data.update(saved, review="accepted", review_note="用户已接受并写入，已自动读回。无需再次提交或提醒审核。",
                            verified_fields=list(dict.fromkeys(
                    f for group in fields.values() for f in group)))
                receipt["content"] = json.dumps(data, ensure_ascii=False)
                self.submitted[key] = receipt
                message.content = json.dumps(receipt, ensure_ascii=False)
        self.pending.clear()

    def proof(self, read, kinds):
        """New authorized reads only. Never substitute a preview, list or prior result."""
        verified, found, sources = [], set(), set()
        for (doc_id, field), expected in self.targets.items():
            result = read(READ, {"id": doc_id, "chart": field})
            if not result.get("ok"):
                return "", "无法读回已保存的嵌入图表"
            data = json.loads(result["content"])
            ref = data.get("source")
            if (not ref or ref != expected or data.get("id") != doc_id or data.get("field") != field
                    or data.get("source_current") is not True or not data.get("audit", {}).get("plotted")):
                return "", f"{field} 的来源、版本或绘图数据与当前源表不一致"
            key = ref["source"], ref["chart"]
            if self.sources and key not in self.sources:
                return "", "引用的图表与本轮读取的源表不符"
            sources.add(key)
            found.add(data["kind"])
            label = "文档" if data["kind"] == "document" else "演示"
            verified.append(f"{label} {field} → {ref['chart']} v{ref['version']}（{data['point_count']} 点）")
        if not verified or not set(kinds) <= found:
            return "", "尚未读回所有目标文件的已保存图表"
        if len(kinds) > 1 and len(sources) != 1:
            return "", "文档与演示未引用同一张图表"
        return "、".join(verified) + "，已与源表核对，可手动刷新", ""

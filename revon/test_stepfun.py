"""Offline checks for the exact Step Plan wire and the shared desktop gateway."""
import copy
import json
import unittest

from .gateway import GatewayConfig
from .model import BadRequest, Provider
from .secret_http import SecretSSEFilter, redact_response
from .stepfun import PLAN_MODELS, PLAN_URL, is_plan, normalize_event, response_filter
from .vendors import normalize_usage


class StepPlanTests(unittest.TestCase):
    def route(self, **options):
        return GatewayConfig(upstream=PLAN_URL, wire="openai", upstream_wire="openai",
                             provider_options=options, model_map={"test5": "step-5"})

    def test_chat_effort_usage_and_no_mimo_output_dialect(self):
        for name, spec in PLAN_MODELS.items():
            with self.subTest(name=name):
                request = {"model": "test5" if name == "step-5" else name, "messages": [],
                           "stream": True, "stream_options": {"include_obfuscation": False},
                           "reasoning_effort": "max"}
                before = copy.deepcopy(request)
                body, plan, provider = self.route().prepare_request(request)
                self.assertEqual(request, before)
                self.assertEqual(body["model"], name)
                self.assertEqual(body["max_tokens"], 65536)
                self.assertNotIn("max_completion_tokens", body)
                self.assertEqual(body["reasoning_effort"], "max" if name == "step-5" else "high")
                self.assertEqual(body["stream_options"], {"include_obfuscation": False, "include_usage": True})
                self.assertEqual(plan["request_budget"]["context_window"], spec.context)
                self.assertEqual(provider.profile().cache_mode, "implicit")
                usage = normalize_usage(provider.profile(), {"prompt_tokens": 2200,
                    "prompt_tokens_details": {"cached_tokens": 1856},
                    "completion_tokens_details": {"cached_tokens": 0}})
                self.assertEqual(usage["cached_tokens"], 1856)

    def test_only_exact_subscription_routes_get_native_settings(self):
        for url in ("https://api.stepfun.com/v1", PLAN_URL + "/other", PLAN_URL + "?proxy=1",
                    PLAN_URL.replace("https:", "http:"), PLAN_URL.replace(".com", ".com.example"),
                    PLAN_URL.replace(".com", ".com:8443")):
            self.assertFalse(is_plan(url))
            self.assertEqual(Provider("custom", url).capabilities_for_model("step-5"), {})
        self.assertFalse(is_plan(PLAN_URL.replace("api.", "user@api.")))
        native = Provider("plan", PLAN_URL + "/", default_model="step-5")
        preview = native.profile_for_model("step-5-preview")
        self.assertNotEqual(native.profile().model_kind_id, preview.model_kind_id)
        self.assertNotIn("max", preview.reasoning_efforts)
        self.assertEqual(native.capabilities_for_model("step-3.5-flash"), {})
        self.assertEqual(Provider("other", PLAN_URL, wire="anthropic").capabilities_for_model("step-5"), {})
        raw, _, provider = self.route(adapt=False).prepare_request({"model": "step-5", "stream": True, "messages": []})
        self.assertNotIn("stream_options", raw)
        self.assertIsNone(response_filter(provider, "step-5"))

    def test_custom_limits_and_per_model_vision_are_intersections(self):
        config = self.route(routeCapabilities={"vision": True, "contextWindow": 131072},
                            modelCapabilities={"step-5": {"outputTokenBudget": 8000}})
        body, _, provider = config.prepare_request({"model": "step-5", "messages": []})
        self.assertEqual(body["max_tokens"], 8000)
        self.assertEqual(provider.capabilities_for_model("step-5")["contextWindow"], 131072)
        image = [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}}]}]
        for name in ("step-5", "step-3.7-flash"):
            config.prepare_request({"model": name, "messages": image})
        with self.assertRaisesRegex(BadRequest, "images"):
            config.prepare_request({"model": "step-3.5-flash-2603", "messages": image})
        with self.assertRaisesRegex(BadRequest, "maxOutputTokens"):
            self.route().prepare_request({"model": "step-5", "messages": [], "max_tokens": 128001})

    def test_step5_ceiling_and_replayed_tool_turn(self):
        call = {"id": "call_a", "type": "function", "function": {"name": "read", "arguments": "{}"}}
        request = {"model": "step-5", "reasoning_effort": "xhigh", "max_completion_tokens": 128000,
                   "messages": [{"role": "assistant", "content": "", "reasoning": "sample",
                                 "reasoning_content": "sample", "tool_calls": [call]},
                                {"role": "tool", "tool_call_id": "call_a", "content": "done"}]}
        body, _, _ = self.route().prepare_request(request)
        self.assertEqual(body["max_tokens"], 128000)
        self.assertEqual(body["reasoning_effort"], "xhigh")
        self.assertEqual(body["messages"][0]["tool_calls"], [call])
        self.assertEqual(body["messages"][0]["reasoning_content"], "sample")
        self.assertNotIn("reasoning", body["messages"][0])
        self.assertIn("reasoning", request["messages"][0])
        self.assertEqual(body["messages"][1], request["messages"][1])
        with self.assertRaises(ValueError):
            self.route().prepare_request({**request, "max_tokens": 20})

    def test_stream_aliases_collapse_before_redaction_and_usage_occurs_once(self):
        stream = SecretSSEFilter(normalize_event=normalize_event)
        frames = [{"choices": [{"index": 0, "delta": delta}]} for delta in (
            {"reasoning": "a", "reasoning_content": "a"}, {"reasoning": "b"}, {"content": "answer"})]
        frames.append({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                       "usage": {"prompt_tokens": 10}})
        output = b"".join(stream.feed(b"data: " + json.dumps(frame).encode() + b"\n\n") for frame in frames)
        output += stream.feed(b"data: [DONE]\n\n")
        events = [json.loads(line[6:]) for line in output.splitlines() if line.startswith(b"data: {")]
        deltas = [c["delta"] for e in events for c in e["choices"]]
        self.assertFalse(any("reasoning" in d for d in deltas))
        self.assertEqual("".join(d.get("reasoning_content", "") for d in deltas), "ab")
        self.assertEqual("".join(d.get("content", "") for d in deltas), "answer")
        self.assertEqual(sum("usage" in e for e in events), 1)
        raw = json.dumps({"choices": [{"message": {"reasoning": "r", "content": "text"}}]})
        message = json.loads(redact_response(raw, normalize_event=normalize_event))["choices"][0]["message"]
        self.assertEqual(message, {"reasoning_content": "r", "content": "text"})
        self.assertIn("reasoning", json.loads(redact_response(raw))["choices"][0]["message"])

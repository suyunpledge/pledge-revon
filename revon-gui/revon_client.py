"""与 revon gateway 通信的最小 OpenAI 兼容客户端。

gateway 接受 /v1/chat/completions（已确认 wire 协议），我们用内置 urllib +
socket，不引入 requests/aiohttp 等额外依赖。

支持：
  - 非流式（一次性返回完整 JSON）
  - 流式（SSE，逐 chunk 回调）
  - 健康检查（GET /v1/models）

客户端 = 消费面，给 GUI 的"交互客户端"标签页用。
"""
from __future__ import annotations

import json
import http.client
import inspect
import random
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from typing import Callable
from http_transport import open_response, RequestCancelled
from model_admission import local_model_slot, MAX_QUEUE_SECONDS, ModelAdmissionError
from revon.secrets import SecretScope, redact, VendorCredential, is_code_path, source_arguments, source_observation
from revon.planning import TaskPlan
from revon.request_timing import (gateway_client_timeout, request_timeout, transient_disconnect, STEP_WORK_WAIT,
                                 METADATA_RESPONSE_TIMEOUT, TOOL_RESPONSE_TIMEOUT)


@dataclass
class ChatMessage:
    role: str
    content: str
    # 工具循环用（OpenAI 协议）：assistant 带 tool_calls、tool 带 tool_call_id
    tool_calls: list | None = None
    tool_call_id: str = ""
    reasoning_content: str = ""
    # Local transcript metadata; never included in the wire message.
    user_text: str | None = None
    attachment_names: tuple[str, ...] = ()
    responses_replay: list | None = None
    steps: list | None = None  # Local elapsed timings for the reply.
    todos: list | None = None  # Latest checklist for this user turn, including interrupted turns.
    task_plan: TaskPlan | None = None
    interrupted: bool = False
    requested_planning: str | None = None
    turn_usage: dict | None = None
    work_checks: dict | None = None  # Host-side acceptance receipts; never serialized onto the wire.
    document_refs: tuple[str, ...] = ()  # Only conversation-owned, integrity-checked text snapshots.
    work_pngs: dict | None = None  # Local attachment references and source names.
    decision_state: str = ''  # Desktop-owned tool reply marker; never sent to the model.
    reply_error: str = ''  # Local failure for this user turn, excluded from model history.
    selected_skill: str = ''  # Only the selection is stored; its permissions are rechecked on resume.
    work_turn: str = ''  # Host-generated idempotency token. Never sent as part of the message.
    review_info: dict | None = None  # Local review affordance only. Never an approval.
    code_receipt: dict | None = None  # Local UI only, not included in to_dict().
    writer_focus: dict | None = None  # Local selection and manuscript revision, retained on retries.
    writer_refs: list | None = None  # Reference snapshots for this turn, never in ordinary model history.
    role_decision: dict | None = None  # A historical label, not an executable grant.

    def to_dict(self, secret_scope=None) -> dict:
        d: dict = {"role": self.role, "content": self.content}
        if self.tool_calls:
            d["tool_calls"] = self.tool_calls
        if self.tool_call_id:
            d["tool_call_id"] = self.tool_call_id
        if self.reasoning_content:
            d["reasoning_content"] = self.reasoning_content
        if self.responses_replay:
            d["responses_replay"] = self.responses_replay
        return secret_scope.protect(d) if secret_scope is not None else redact(d)

    def to_session_dict(self) -> dict:
        data = self.to_dict()
        if self.role == 'tool' and self.tool_call_id and self.decision_state in ('pending', 'answered'):
            data['decision_state'] = self.decision_state
        if self.role == 'user' and self.work_turn:
            data['work_turn'] = self.work_turn
        if self.role == 'user' and self.writer_focus:
            data['writer_focus'] = self.writer_focus
        if self.role == 'user' and self.writer_refs:
            data['writer_refs'] = redact(self.writer_refs[:6])
        if self.role == 'user' and self.role_decision:
            data['role_decision'] = self.role_decision
        if self.role == 'assistant' and self.code_receipt:
            data['code_receipt'] = redact(self.code_receipt)
        if self.role == 'assistant' and not self.tool_calls and self.review_info:
            data['review_info'] = redact(self.review_info)
        if self.role == 'user' and self.selected_skill:
            data['selected_skill'] = self.selected_skill
        if self.role == 'user' and self.document_refs:
            data['document_refs'] = list(self.document_refs)
        if self.role == 'user' and self.work_pngs:
            data['work_pngs'] = redact(self.work_pngs)
        if self.role == "user" and self.work_checks:
            data["work_checks"] = redact(self.work_checks)
        if self.role == "user" and self.turn_usage:
            data["turn_usage"] = self.turn_usage
        if self.role == "user" and self.requested_planning is not None:
            data["requested_planning"] = self.requested_planning
        if self.role == "user" and self.todos:
            data["todos"] = self.todos
        if self.role == "user" and self.task_plan:
            data["task_plan"] = self.task_plan.to_dict()
        if self.role == "user" and self.interrupted:
            data["interrupted"] = True
        if self.role == "user" and self.reply_error:
            data["reply_error"] = redact(self.reply_error)
        if self.role == "assistant" and self.steps:
            data["steps"] = self.steps
        if self.role == "user" and self.attachment_names and self.user_text is not None:
            data["display"] = redact({"text": self.user_text, "attachments": list(self.attachment_names)})
        return data

    @classmethod
    def from_session_dict(cls, data: dict) -> ChatMessage:
        display = data.get("display")
        text, names = None, ()
        if data["role"] == "user" and isinstance(display, dict):
            saved_text, saved_names = display.get("text"), display.get("attachments")
            if isinstance(saved_text, str) and isinstance(saved_names, list):
                names = tuple(name for name in saved_names if isinstance(name, str) and name)
                if names:
                    text = saved_text
        from revon.openai_responses import replay_items
        from revon.todos import checked
        try:
            saved_todos = checked(data.get('todos')) if data['role'] == 'user' and data.get('todos') else None
        except ValueError:
            saved_todos = None
        plan = None
        if data['role'] == 'user' and isinstance(data.get('task_plan'), dict):
            fields = dict(data['task_plan'])
            level = fields.pop('level', None)
            try:
                plan = TaskPlan.parse(json.dumps(fields, ensure_ascii=False), level)
            except ValueError:
                pass
        return cls(data["role"], data["content"], tool_calls=data.get("tool_calls"),
                   tool_call_id=str(data.get("tool_call_id") or ""),
                   decision_state=data['decision_state'] if data['role'] == 'tool' and data.get('tool_call_id')
                       and data.get('decision_state') in ('pending', 'answered') else '',
                   reasoning_content=str(data.get("reasoning_content") or ""),
                   user_text=text, attachment_names=names,
                   work_turn=data['work_turn'] if data['role']=='user' and isinstance(data.get('work_turn'), str) else '',
                   writer_focus=data['writer_focus'] if data['role']=='user' and isinstance(data.get('writer_focus'),dict) else None,
                   role_decision=data['role_decision'] if data['role']=='user' and isinstance(data.get('role_decision'),dict) else None,
                   writer_refs=[v for v in data['writer_refs'][:6] if isinstance(v,dict) and isinstance(v.get('text'),str)]
                       if data['role']=='user' and isinstance(data.get('writer_refs'),list) else None,
                   code_receipt=data['code_receipt'] if data['role']=='assistant' and isinstance(data.get('code_receipt'),dict) else None,
                   review_info=data['review_info'] if data['role']=='assistant' and isinstance(data.get('review_info'), dict) else None,
                   selected_skill=data['selected_skill'] if data['role'] == 'user' and
                       isinstance(data.get('selected_skill'), str) else '',
                   document_refs=tuple(r for r in data['document_refs'] if isinstance(r, str))
                       if data['role'] == 'user' and isinstance(data.get('document_refs'), list) else (),
                   work_pngs={k: v for k, v in data['work_pngs'].items() if isinstance(v, str)}
                       if data['role'] == 'user' and isinstance(data.get('work_pngs'), dict) else None,
                   todos=saved_todos, task_plan=plan,
                   work_checks=data.get("work_checks") if data["role"] == "user" and
                       isinstance(data.get("work_checks"), dict) and isinstance(data["work_checks"].get("requirements"), list) else None,
                   turn_usage=data.get("turn_usage") if data["role"] == "user" and isinstance(data.get("turn_usage"), dict) else None,
                   requested_planning=data.get('requested_planning') if data['role'] == 'user'
                       and data.get('requested_planning') in ('none', 'low', 'medium', 'high') else None,
                   interrupted=data['role'] == 'user' and data.get('interrupted') is True,
                   reply_error=data['reply_error'] if data['role'] == 'user' and isinstance(data.get('reply_error'), str) else '',
                   responses_replay=replay_items(data.get("responses_replay")),
                   steps=[s for s in data["steps"][-128:] if isinstance(s, dict)
                          and isinstance(s.get("label"), str) and type(s.get("at")) is int
                          and type(s.get("ms")) is int] if isinstance(data.get("steps"), list) else None)


@dataclass
class CompletionResult:
    text: str
    model: str = ""
    usage: dict | None = None
    raw: dict | None = None
    # 流式累积的工具调用（OpenAI delta 形状：{id,type,function:{name,arguments}}）
    tool_calls: list[dict] = field(default_factory=list)
    reasoning_content: str = ""
    responses_replay: list = field(default_factory=list)


class GatewayError(RuntimeError):
    def __init__(self, message):
        super().__init__(redact(str(message)))


class ModelStreamInterrupted(GatewayError):
    """A model request may be repeated with the same committed tool history."""


class ModelOutputRejected(GatewayError):
    def __init__(self, reason, usage):
        super().__init__(reason)
        self.usage = usage


def check_model_credit(detail, status=None):
    """Surface permanent provider refusals before scheduling a transport retry."""
    from revon.provider_errors import HINTS, provider_error_kind
    kind = provider_error_kind(status, detail)
    if kind and kind != 'rate_limit':
        label = f'HTTP {status} · ' if status else ''
        raise GatewayError(label + HINTS[kind])


def http_error_detail(error, limit=500):
    try:
        if hasattr(error, "_keystone_detail"):
            return redact(error._keystone_detail)[:limit]
        return redact(error.read(limit).decode("utf-8", errors="replace"))
    except (OSError, ValueError, http.client.HTTPException):
        return redact(str(error.reason))
    finally:
        error.close()


class GenerationCancelled(GatewayError):
    pass


def _connection_detail(timing, first_event_ms=None):
    """Keep only the local gateway's bounded numeric diagnostics in the saved timeline."""
    if timing == 'seed_reuse;dur=0':
        return '已复用连接'
    match = re.fullmatch(r'seed_connect;dur=([0-9]{1,8})', timing)
    if match:
        return f'建连 {int(match[1]) / 1000:.1f} 秒'
    match = re.fullmatch(r'step_(connect|reuse);dur=([0-9]{1,8}), step_send;dur=([0-9]{1,8}), '
                         r'step_headers;dur=([0-9]{1,8})(, step_redial)?', timing)
    if not match:
        return ''
    if match[1] == 'reuse':
        connection = '已复用连接'
    else:
        label = '建连（重连一次）' if match[5] else '建连'
        connection = f'{label} {int(match[2])} 毫秒'
    detail = f'{connection} · 发送 {int(match[3])} 毫秒 · 等待响应头 {int(match[4])} 毫秒'
    if first_event_ms is not None:
        detail += f' · 响应头后首个有效事件 {first_event_ms} 毫秒'
    return detail


def _admission_delay(req, error):
    """Only a marked refusal from the same loopback gateway proves it did not dispatch."""
    if (error.code != 503 or not error.headers or error.headers.get('X-Keystone-Retryable') != '1'
            or error.geturl() != req.full_url
            or urllib.parse.urlsplit(req.full_url).hostname not in {'localhost', '127.0.0.1', '::1'}):
        return None
    detail = http_error_detail(error)
    error._keystone_detail = detail  # Preserve ordinary HTTP diagnostics on a nonmatching body.
    try:
        data = json.loads(detail)
    except ValueError:
        return None
    if (not isinstance(data, dict) or data.get('execution_state') != 'not_started'
            or not isinstance(data.get('error'), dict) or data['error'].get('type') != 'gateway_busy'):
        return None
    try:
        delay = int(error.headers.get('Retry-After', '1'))
    except ValueError:
        return float('inf')  # Still a known refusal; do not guess when the server is ready.
    return delay + random.uniform(0, .2) if 0 <= delay <= 2 else float('inf')


@contextmanager
def open_model_response(req, timeout, cancel_event, progress=None, *, opener=None, gateway=True):
    opener = open_response if opener is None else opener
    deadline = time.monotonic() + min(timeout, MAX_QUEUE_SECONDS)
    try:
        with local_model_slot(req.full_url, deadline, cancel_event, progress), ExitStack() as stack:
            refusals = 0
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise RequestCancelled('已取消模型请求')
                try:
                    response = stack.enter_context(opener(req, timeout=timeout, cancel_event=cancel_event))
                    break
                except urllib.error.HTTPError as error:
                    delay = _admission_delay(req, error) if gateway else None
                    if delay is None:
                        raise
                    error.close()
                # Another desktop or service can own the remaining gateway slots.
                # Only retry admission before headers. Never replay a response body.
                delay = max(delay, min(5.0, .25 * 2 ** min(refusals, 5)))
                if time.monotonic() + delay >= deadline:
                    raise ModelAdmissionError('网关持续繁忙，本次模型请求未执行。')
                if progress and refusals == 0:
                    progress('queue', '本地网关繁忙 · 等待可用位置')
                refusals += 1
                if cancel_event is None:
                    time.sleep(delay)
                else:
                    cancel_event.wait(delay)
            yield response
    except ModelAdmissionError as error:
        raise GatewayError(str(error)) from None


def _submit_tool(req, timeout, cancel_event, run_id, action_id):
    deadline = time.monotonic() + timeout
    remaining = timeout
    meta = {'run_id': run_id, 'action_id': action_id, 'execution_state': 'not_started'}
    for attempt in range(3):
        if cancel_event is not None and cancel_event.is_set():
            return {'ok': False, 'error': '已停止，工具未执行。', 'meta': {**meta, 'error_code': 'cancelled'}}
        try:
            # Once a POST is in flight, collect its receipt even if the user stops.
            with open_response(req, timeout=remaining, cancel_event=None) as response:
                return json.loads(response.read().decode('utf-8', 'replace'))
        except urllib.error.HTTPError as error:
            delay = _admission_delay(req, error)
            if delay is None:
                raise
        if attempt == 2 or time.monotonic() + delay >= deadline:
            break
        if cancel_event is None:
            time.sleep(delay)
        else:
            cancel_event.wait(delay)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
    return {'ok': False, 'error': '网关繁忙，本次工具未执行，可以稍后重试。',
            'meta': {**meta, 'error_code': 'gateway_busy', 'retryable': True}}


def call_gateway_tool(client, name, arguments, cancel_event, **context):
    """Forward the desktop turn's stop signal when this client supports admission retries."""
    dispatch = client.call_tool
    try:
        parameter = inspect.signature(dispatch).parameters.get('cancel_event')
    except (TypeError, ValueError):
        parameter = None
    if parameter is not None and parameter.kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD,
                                                     inspect.Parameter.KEYWORD_ONLY):
        context['cancel_event'] = cancel_event
    return dispatch(name, arguments, **context)


class RevonGatewayClient:
    """与 revon gateway（默认 127.0.0.1:8799）通信。"""

    def __init__(self, base_url: str = "http://127.0.0.1:8799",
                 api_key: str = "", timeout: float | None = None):
        self.base_url = base_url.rstrip("/")
        self._credential = VendorCredential(api_key, self.base_url)
        self.api_key = self._credential.ref
        self.secret_scope = SecretScope()
        self.secret_session = __import__('uuid').uuid4().hex
        self.conversation_id = ''
        self._explicit_timeout = timeout is not None
        self.timeout = request_timeout(timeout, default=gateway_client_timeout())
        self.plugin_policy_version = 0

    # ── 工具方法 ──
    def set_upstream_timeout(self, seconds=0):
        if not self._explicit_timeout:
            self.timeout = gateway_client_timeout(seconds)

    def reset_secret_session(self):
        self.secret_scope.close()
        self.secret_scope = SecretScope()
        self.secret_session = __import__('uuid').uuid4().hex

    def _request(self, method: str, path: str, body: dict | None = None,
                 stream: bool = False) -> urllib.request.Request:
        url = f"{self.base_url}{path}"
        data = None
        headers = {"Content-Type": "application/json",
                   "User-Agent": "revon-gui/0.1", "X-Keystone-Secret-Scope": self.secret_session}
        if self.conversation_id and path == '/v1/chat/completions':
            headers['X-Revon-Conversation'] = self.conversation_id
        if self.api_key:
            headers.update(self._credential._header(url, wire='openai'))
        if body is not None:
            data = json.dumps(self.secret_scope.protect(body), ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        return req

    # ── 工具桥（gateway 需以 --tools 启动）──

    def list_models(self, *, timeout=METADATA_RESPONSE_TIMEOUT, cancel_event=None) -> list[str]:
        request = self._request("GET", "/v1/models")
        with open_response(request, timeout=timeout, cancel_event=cancel_event) as response:
            payload = json.loads(response.read())
        return [row["id"] for row in payload.get("data", [])
                if isinstance(row, dict) and isinstance(row.get("id"), str) and row["id"]]

    def list_tools(self, *, timeout: float | None = None) -> list[dict]:
        """GET /v1/tools → OpenAI function 工具定义列表。gateway 未开工具桥时抛 GatewayError。"""
        req = self._request("GET", "/v1/tools")
        try:
            with open_response(req, timeout=METADATA_RESPONSE_TIMEOUT if timeout is None else timeout, cancel_event=None) as resp:
                data = redact(json.loads(resp.read().decode("utf-8", "replace")))
        except urllib.error.HTTPError as e:
            raise GatewayError(f"HTTP {e.code}: {http_error_detail(e)}") from None
        except (urllib.error.URLError, OSError) as e:
            raise GatewayError(str(e)) from None
        tools = data.get("data") if isinstance(data, dict) else None
        self.plugin_policy_version = (1 if isinstance(data, dict)
            and type(data.get("plugin_policy_version")) is int and data["plugin_policy_version"] == 1 else 0)
        if not isinstance(tools, list):
            raise GatewayError(f"/v1/tools 响应结构异常: {str(data)[:200]}")
        return tools

    def call_tool(self, name: str, arguments: dict, *, timeout: float | None = None,
                  plugin_context: dict | None = None, cancel_event=None) -> dict:
        """POST /v1/tools/call → gateway 走完整 policy gate 执行一个 revon 工具。"""
        run_id, action_id = (__import__('uuid').uuid4().hex for _ in range(2))
        canonical = name.removeprefix("keystone_")
        body = {"name": name, "arguments": source_arguments(canonical, arguments or {}),
                'run_id': run_id, 'action_id': action_id, 'single_action': True}
        if plugin_context is not None:
            if self.plugin_policy_version != 1:
                self.list_tools(timeout=timeout)
            if self.plugin_policy_version != 1:
                raise GatewayError("网关不支持插件 Policy 上下文；请更新并重启网关，插件执行已阻止")
            body["plugin_context"] = plugin_context
        req = self._request("POST", "/v1/tools/call", body)
        tool_timeout = TOOL_RESPONSE_TIMEOUT if timeout is None else timeout
        if timeout is None and name == 'shell_exec' and isinstance(arguments, dict):
            try:
                execution_timeout = request_timeout(arguments.get('timeout', 0), default=0)
            except ValueError:
                execution_timeout = 0  # The tool host validates malformed arguments.
            tool_timeout = max(tool_timeout, execution_timeout + 30)
        try:
            result = _submit_tool(req, tool_timeout, cancel_event, run_id, action_id)
            if (canonical in ('read_file', 'read_range') and result.get('ok') and isinstance(result.get('content'), str)
                    and isinstance(arguments, dict) and isinstance(arguments.get('path'), str) and is_code_path(arguments['path'])):
                meta = result.get('meta') or {}
                start = meta.get('start')
                result['content'] = source_observation(self.secret_scope.protect_text(result['content'], code=True),
                    start if start == meta.get('end') else None)
            return redact(result)
        except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as e:
            detail = f"HTTP {e.code}: {http_error_detail(e)}" if isinstance(e, urllib.error.HTTPError) else str(e)
            error = GatewayError(detail)
            error.run_id, error.action_id = run_id, action_id
            raise error from None  # Query these IDs; never resend on transport failure.

    def review_changes(self, identifiers, *, revert=False):
        """Review or explicitly undo recorded host changes; never retry writes."""
        req = self._request('POST', '/v1/changes/' + ('revert' if revert else 'review'),
                            {'change_ids': identifiers})
        try:
            with open_response(req, timeout=90, cancel_event=None) as resp:
                return redact(json.loads(resp.read().decode('utf-8')))
        except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as exc:
            detail = f'HTTP {exc.code}: {http_error_detail(exc)}' if isinstance(exc, urllib.error.HTTPError) else str(exc)
            raise GatewayError(detail) from None

    # ── 健康检查 ──
    def health(self, *, cancel_event=None) -> tuple[bool, str]:
        try:
            req = self._request("GET", "/v1/models")
            with open_response(req, timeout=5, cancel_event=cancel_event) as resp:
                if resp.status == 200:
                    return True, f"HTTP {resp.status}"
                return False, f"HTTP {resp.status}"
        except RequestCancelled as exc:
            raise GenerationCancelled("已停止生成") from exc
        except urllib.error.HTTPError as e:
            e.close()
            return False, redact(f"HTTP {e.code} {e.reason}")
        except (urllib.error.URLError, socket.timeout, ConnectionRefusedError) as e:
            return False, redact(f"连接失败：{e}")
        except Exception as e:
            return False, redact(f"{type(e).__name__}: {e}")

    # ── 非流式 ──
    def chat(self, messages: list[ChatMessage], model: str = "default",
             temperature: float = 0.7, max_tokens: int | None = None,
             reasoning_effort: str | None = None, cancel_event=None) -> CompletionResult:
        body = {
            "model": model,
            "messages": [m.to_dict(self.secret_scope) for m in messages],
            "temperature": temperature,
            "stream": False,
        }
        if max_tokens:
            body["max_tokens"] = max_tokens
        if reasoning_effort:
            body["reasoning_effort"] = reasoning_effort
        req = self._request("POST", "/v1/chat/completions", body)
        try:
            with open_model_response(req, self.timeout, cancel_event) as resp:
                from revon.secret_http import redact_response
                raw = resp.read(2 * 1024 * 1024 + 1)
                if len(raw) > 2 * 1024 * 1024:
                    raise GatewayError("响应超过 2 MiB，请缩小请求")
                raw_text = redact_response(raw).decode('utf-8')
        except RequestCancelled:
            raise GenerationCancelled("已停止生成") from None
        except urllib.error.HTTPError as e:
            err_body = http_error_detail(e)
            check_model_credit(err_body, e.code)
            raise GatewayError(f"HTTP {e.code}: {err_body}") from None
        except (urllib.error.URLError, socket.timeout) as e:
            if cancel_event is not None and cancel_event.is_set():
                raise GenerationCancelled("已停止生成") from None
            raise GatewayError(f"网络错误：{e}") from None
        except OSError as e:
            if cancel_event is not None and cancel_event.is_set():
                raise GenerationCancelled("已停止生成") from None
            raise GatewayError(f"连接中断：{e}") from None

        try:
            data = json.loads(raw_text)
        except json.JSONDecodeError as e:
            raise GatewayError(f"非 JSON 响应：{raw_text[:200]}") from None

        if isinstance(data, dict) and data.get('error'):
            check_model_credit(data['error'])
        choices = data.get("choices") if isinstance(data, dict) else None
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise GatewayError(f"响应无 choices：{raw_text[:300]}")
        message = choices[0].get("message")
        if not isinstance(message, dict) or not isinstance(message.get("content", ""), (str, type(None))):
            raise GatewayError("上游回复 message.content 必须为文本")
        text = message.get("content") or ""
        return CompletionResult(
            text=text,
            model=data.get("model", model),
            usage=data.get("usage"),
            raw=data,
            reasoning_content=str(message.get("reasoning_content") or ""),
        )

    def plan_task(self, messages, level, *, model="default", cancel_event=None, on_usage=None):
        """GUI's streaming path uses the same bounded, tool-free plan contract."""
        from revon.planning import planning_level, planning_prompt, token_cap, TaskPlan, PlanningError
        planning_level(level)
        if level == 'none':
            return None, None
        inputs = [ChatMessage('system', planning_prompt(level)),
                  *[m for m in messages if m.role in {'user', 'assistant'}]]
        result = self.chat(inputs, model=model, max_tokens=token_cap(level), cancel_event=cancel_event)
        if on_usage:
            on_usage(result.usage)
        raw = result.raw or {}
        choices = raw.get('choices') or []
        if choices and choices[0].get('finish_reason') in {'length', 'max_tokens'}:
            raise PlanningError('Planner exhausted its output budget; no execution started')
        if result.tool_calls or (choices and (choices[0].get('message') or {}).get('tool_calls')):
            raise PlanningError('Planner attempted to call tools')
        return TaskPlan.parse(self.secret_scope.protect_text(result.text), level), result.usage

    # ── 流式（SSE） ──
    def review_code(self, code, *, model='default', cancel_event=None):
        from revon.code_review import review_messages, ReviewReport, REVIEW_TOKENS
        inputs, truncated, chars = review_messages(code, self.secret_scope)
        result = self.chat([ChatMessage(m['role'], m['content']) for m in inputs],
                           model=model, max_tokens=REVIEW_TOKENS, temperature=0.3, cancel_event=cancel_event)
        choices = (result.raw or {}).get('choices') or []
        if result.tool_calls or (choices and (choices[0].get('message') or {}).get('tool_calls')):
            raise GatewayError('Review model attempted a tool call; no tool was executed')
        text = self.secret_scope.protect_text(result.text).strip()
        if not text or len(text) > 16000:
            raise GatewayError('Review model returned empty or oversized feedback')
        return ReviewReport(text, result.usage or {}, result.model, truncated=truncated, reviewed_chars=chars)

    def stream_chat(self, messages: list[ChatMessage], model: str = "default",
                    temperature: float = 0.7,
                    reasoning_effort: str | None = None,
                    on_chunk: Callable[[str], None] | None = None,
                    cancel_event: threading.Event | None = None,
                    tools: list[dict] | None = None,
                    system: str | None = None,
                    on_progress: Callable[[str, str], None] | None = None,
                    retryable_office_round: bool = False,
                    disable_thinking: bool = False,
                    stream_wait: str = '',
                    max_tokens: int | None = None,
                    ) -> CompletionResult:
        def check_cancelled():
            if cancel_event is not None and cancel_event.is_set():
                raise GenerationCancelled("已停止生成")

        check_cancelled()
        # Keep stable caller instructions first and use the same secret scope
        # as the rest of the conversation.
        prefix = [ChatMessage("system", system)] if system else []
        body = {
            "model": model,
            "messages": [m.to_dict(self.secret_scope) for m in (*prefix, *messages)],
            "temperature": temperature,
            "stream": True,
        }
        if max_tokens is not None:
            body["max_tokens"] = max_tokens
        if tools:
            body["tools"] = tools
        if reasoning_effort:
            body["reasoning_effort"] = reasoning_effort
        elif disable_thinking:
            body["thinking"] = {"type": "disabled"}
        req = self._request("POST", "/v1/chat/completions", body)
        full_text_parts: list[str] = []
        if retryable_office_round:
            req.add_header('X-Keystone-Retryable-Office', '1')
        if stream_wait in ('initial', 'continuation', 'idle', STEP_WORK_WAIT):
            req.add_header('X-Revon-Stream-Wait', stream_wait)
        reasoning_parts: list[str] = []
        usage = None
        model_name = ""
        completed = False
        rejected = ''
        first_packet = True
        tool_acc: dict[int, dict] = {}   # 按 index 累积 delta.tool_calls
        responses_replay = []
        from revon.openai_responses import replay_items
        from revon.secret_http import SecretSSEFilter, has_model_delta, iter_model_sse
        fence = SecretSSEFilter()
        try:
            with open_model_response(req, self.timeout, cancel_event, on_progress) as resp:
                received_headers = time.perf_counter()
                timing = getattr(resp, 'headers', {}).get('Server-Timing', '')
                step_timing = timing.startswith('step_') and bool(_connection_detail(timing))
                def safe_lines():
                    for upstream_line in iter_model_sse(resp):
                        yield from fence.feed(upstream_line).splitlines(keepends=True)
                    yield from fence.finish().splitlines(keepends=True)
                for line in safe_lines():
                    check_cancelled()
                    raw = line.decode("utf-8", errors="replace").rstrip("\n")
                    if not raw.startswith("data:"):
                        continue
                    payload = raw[len("data:"):].strip()
                    if payload == "[DONE]":
                        completed = True
                        break
                    try:
                        ev = json.loads(payload)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(ev, dict):
                        continue
                    if ev.get("error"):
                        detail = ev['error']
                        check_model_credit(detail)
                        if (isinstance(detail, dict) and detail.get('code') == 'keystone_upstream_failure'
                                and detail.get('retryable') is True):
                            if completed or rejected:
                                break  # Only trailing usage was lost.
                            raise ModelStreamInterrupted("上游模型流式连接中断。")
                        raise GatewayError(f"上游流式请求失败：{str(ev['error'])[:500]}")
                    if isinstance(ev.get("usage"), dict):
                        usage = ev["usage"]
                    if not model_name and ev.get("model"):
                        model_name = ev.get("model", "")
                    choices = ev.get("choices") or []
                    if not isinstance(choices, list):
                        continue
                    if first_packet and on_progress and (not step_timing or any(has_model_delta(c) for c in choices)):
                        first_packet = False
                        gap_ms = round((time.perf_counter() - received_headers) * 1000)
                        on_progress('packet', _connection_detail(timing, gap_ms))
                    for choice in choices:
                        if not isinstance(choice, dict):
                            continue
                        if choice.get("finish_reason") in {"length", "max_tokens"}:
                            raise GatewayError("模型输出达到上限，回复尚未完成；本轮工具调用未执行。")
                        if choice.get('finish_reason') in ('content_filter', 'refusal', 'safety'):
                            rejected = '供应商拦截了本轮回复。'
                        elif choice.get('finish_reason') == 'repetition_truncation':
                            rejected = '供应商因重复输出截断了本轮回复。'
                        if choice.get("finish_reason") is not None:
                            completed = True
                        delta = choice.get("delta", {}) or {}
                        if not isinstance(delta, dict):
                            continue
                        if delta.get('refusal'):
                            rejected = '模型拒绝了这条请求。'
                        reasoning = delta.get("reasoning_content")
                        if isinstance(reasoning, str) and reasoning:
                            if not reasoning_parts and on_progress:
                                on_progress('reasoning', '')
                            reasoning_parts.append(reasoning)
                        if delta.get("responses_replay"):
                            responses_replay.extend(replay_items(delta["responses_replay"]))
                        piece = delta.get("content", "")
                        if isinstance(piece, str) and piece:
                            full_text_parts.append(piece)
                            if on_chunk:
                                on_chunk(piece)
                        # 工具调用按 index 增量拼装（name/arguments 可能分片到达）
                        for item in (delta.get("tool_calls") or []):
                            if not isinstance(item, dict):
                                continue
                            idx = item.get("index")
                            if not isinstance(idx, int):
                                idx = 0
                            if idx not in tool_acc and on_progress:
                                fn = item.get("function")
                                name = fn.get("name") if isinstance(fn, dict) else None
                                on_progress('tool_call', name if isinstance(name, str) else '')
                            slot = tool_acc.setdefault(
                                idx, {"id": "", "type": "function",
                                      "function": {"name": "", "arguments": ""}})
                            if item.get("id"):
                                slot["id"] = str(item["id"])
                            if isinstance(item.get("extra_content"), dict) and "google" in item["extra_content"]:
                                slot["extra_content"] = {"google": item["extra_content"]["google"]}
                            fn = item.get("function") or {}
                            if isinstance(fn, dict):
                                if fn.get("name"):
                                    slot["function"]["name"] += str(fn["name"])
                                if fn.get("arguments"):
                                    if on_progress and not slot["function"]["arguments"]:
                                        on_progress('tool_args', slot["function"]["name"])
                                    slot["function"]["arguments"] += str(fn["arguments"])
                        if choice.get("finish_reason") == "tool_calls" and on_progress:
                            on_progress('tool_finish', '')
        except RequestCancelled as exc:
            raise GenerationCancelled("已停止生成") from exc
        except urllib.error.HTTPError as e:
            check_cancelled()
            err_body = http_error_detail(e)
            check_model_credit(err_body, e.code)
            if e.code in (502, 504) and (e.headers or {}).get('X-Keystone-Retryable') != '0':
                raise ModelStreamInterrupted(f"HTTP {e.code}: {err_body}") from None
            raise GatewayError(f"HTTP {e.code}: {err_body}") from None
        except (OSError, http.client.IncompleteRead) as e:
            check_cancelled()
            if not transient_disconnect(e):
                raise GatewayError(f"流式连接中断：{e}") from None
            if not completed and not rejected:
                raise ModelStreamInterrupted(f"流式连接中断：{e}") from None
        check_cancelled()
        if rejected:
            raise ModelOutputRejected(rejected, usage)
        if not completed:
            raise ModelStreamInterrupted("流式连接提前结束，回复尚未完成；请重试。")
        return CompletionResult(
            text="".join(full_text_parts),
            model=model_name or model,
            tool_calls=[tool_acc[k] for k in sorted(tool_acc)],
            usage=usage,
            reasoning_content="".join(reasoning_parts),
            responses_replay=responses_replay,
        )

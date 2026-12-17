"""Loopback protocol gateway.

This is the component that was built (and proven) while wiring Claude Code into
the fleet: some agent CLIs refuse a provider that does not advertise the model
they were told to use, and a few compute their request path from the base URL.
A local gateway fixes both without touching the vendor's config:

* serves ``/v1/models`` with the ids we want to advertise
* forwards ``/v1/messages`` (Anthropic wire) and ``/v1/chat/completions``
  (OpenAI wire) to the upstream root, so the CLI's own ``/v1`` prefix is not
  doubled
* logs every request, which is how the ``/v1/v1/messages`` bug was found
"""

from __future__ import annotations

import hashlib
import json
import re
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .protocol import PROTOCOL_VERSION

HOP_BY_HOP = {
    "host", "connection", "content-length", "transfer-encoding",
    "accept-encoding", "keep-alive", "proxy-authenticate", "te",
    "trailers", "upgrade",
}

_GATEWAY_BUSY = {"error": {"type": "gateway_busy", "message": "Gateway is at capacity"},
                 "execution_state": "not_started"}


def _finish_refusal(sock):
    # Windows may reset a connection closed with unread request bytes, losing
    # the HTTP status. Give the peer sending its body a bounded chance to read
    # the already-sent reply before shutting down the socket.
    try:
        deadline = time.monotonic() + .05
        remaining = 64 * 1024
        while remaining and (wait := deadline - time.monotonic()) > 0:
            sock.settimeout(wait)
            chunk = sock.recv(min(8192, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
    except OSError:
        pass

# The gateway is a *local* bridge. urllib silently adopts the Windows registry
# proxy by default, which turns every upstream hiccup (or a stale proxy port)
# into a ConnectionRefused that looks like the model is down. Upstream calls are
# made through an opener with proxying disabled unless the caller opts in.
def open_upstream(request: urllib.request.Request, timeout: float, *, proxy: str = "",
                  first_progress_deadline=None, timings=None):
    """Open upstream with explicit proxy selection and no credential redirects."""
    from .secret_http import open_authenticated
    from .seed_transport import AGENT_PLAN_CHAT_URL, open_agent_plan
    if not proxy and request.full_url == AGENT_PLAN_CHAT_URL and request.get_method() == 'POST':
        return open_agent_plan(request, timeout=timeout, first_progress_deadline=first_progress_deadline, timings=timings)
    return open_authenticated(request, timeout=timeout, proxy=proxy)


class GatewayLog:
    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path else None
        self.lines: list[str] = []
        self._lock = threading.Lock()

    #: Rotate at 8 MiB, keep one previous file (same policy as the plugin
    #: audit log) — a long-lived gateway must not grow its log unbounded.
    MAX_LOG_BYTES = 8 * 1024 * 1024

    def _rotate_if_needed(self) -> None:
        try:
            if (self.path.exists()
                    and self.path.stat().st_size >= self.MAX_LOG_BYTES):
                rotated = self.path.with_suffix(self.path.suffix + ".1")
                if rotated.exists():
                    rotated.unlink()
                self.path.replace(rotated)
        except OSError:
            pass  # rotation is best-effort; never block the request path

    def write(self, line: str) -> None:
        from .secrets import redact
        line = redact(line)
        stamped = f"[{time.strftime('%H:%M:%S')}] {line}"
        with self._lock:
            self.lines.append(stamped)
            if len(self.lines) > 2000:
                del self.lines[:1000]
            if self.path:
                try:
                    self.path.parent.mkdir(parents=True, exist_ok=True)
                    self._rotate_if_needed()
                    with self.path.open("a", encoding="utf-8") as fh:
                        fh.write(stamped + "\n")
                except OSError:
                    pass  # a dead log file must not take the gateway down
        print(stamped, file=sys.stderr, flush=True)


class GatewayConfig:
    MAX_ACTIVE_RUNS = 256
    MAX_HTTP_REQUESTS = 32
    CONTROL_CONNECTIONS = 8
    MAX_BODY_BYTES = 64 * 1024 * 1024
    MAX_INFLIGHT_BODY_BYTES = 128 * 1024 * 1024
    CLIENT_IO_TIMEOUT = 30

    def __init__(
        self,
        *,
        upstream: str,
        api_key: str = "",
        port: int = 8799,
        models: list[str] | None = None,
        log_path: Path | None = None,
        wire: str = "anthropic",
        upstream_wire: str = "anthropic",
        model_map: dict[str, str] | None = None,
        proxy: str = "",
        gateway_token: str = "",
        max_auth_failures: int = 5,
        registry=None,
        workspace: str = "",
        policy=None,
        provider_options: dict | None = None,
        warmth_path: Path | None = None,
        _credential=None,
        home: Path | None = None,
        computer=None,
    ) -> None:
        self.upstream = upstream.rstrip("/")
        from .cache_affinity import official_openai_base
        from .opencode import anthropic_base
        self.api_base = (official_openai_base(self.upstream, upstream_wire)
                         or anthropic_base(self.upstream, upstream_wire) or self.upstream)
        from .secrets import VendorCredential, install_logging_redaction
        self._credential = _credential or VendorCredential(api_key, self.upstream)
        self.api_key = self._credential.ref
        install_logging_redaction()
        self.port = port
        self.models = models or []
        self.log = GatewayLog(log_path)
        self.wire = wire                      # wire the *client* speaks
        self.upstream_wire = upstream_wire    # wire the *upstream* speaks
        self.model_map = model_map or {}
        self.proxy = proxy
        from .seed_transport import MimoTransport, SeedTransport, StepPlanTransport
        self.seed_transport = SeedTransport()
        self.mimo_transport = MimoTransport()
        self.step_transport = StepPlanTransport()
        # One SQLite writer, created lazily. Each active stream owns at most one pending record.
        self.step_records = ThreadPoolExecutor(max_workers=1, thread_name_prefix='step-receipts')
        self.gateway_token = gateway_token    # trusted gateway authentication only
        if gateway_token:
            from .secrets import _remember
            _remember(gateway_token)
        self.max_auth_failures = max_auth_failures  # rate limit: lock out after N failures
        # -- tool bridge: optional revon ToolRegistry + workspace root.
        # When attached, GET /v1/tools lists OpenAI function schemas and
        # POST /v1/tools/call executes a tool through the full policy gate.
        self.registry = registry
        # Trusted host only: no HTTP payload may supply or replace this handle.
        self.computer = computer
        from .execution import ActionExecutor
        self.home = Path(home).resolve() if home is not None else None
        self._runtime_temp = None
        self._context_lock = threading.RLock()
        self._contexts = {}
        self._protected_runs = set()
        self._single_users = {}
        self.action_executor = ActionExecutor()
        self.workspace = Path(workspace) if workspace else Path.cwd()
        # Tool-bridge policy: MUST come from the composed user config (never a
        # bare Policy() default — that silently re-permissions the bridge).
        # Headless gateway has nobody to approve an ASK, so non_interactive
        # stays True: unresolved ASK collapses to DENY, same as `revon run`.
        self.policy = policy
        self.provider_options = dict(provider_options or {})
        from .cache_state import CacheWarmth
        from .model import warmth_store
        if warmth_path is None and self.home is not None:
            warmth_path = self.home / 'cache-warmth.json'
        self.cache_warmth = CacheWarmth(warmth_path) if warmth_path else warmth_store()
        self._auth_lock = threading.Lock()
        self._secret_lock = threading.Lock()
        self._secret_scopes = {}
        self._auth_failures: int = 0
        self._auth_locked_until: float = 0.0

    def execution_context(self, run_id='', task_id='', parent_run_id='', *, secret_scope=None, discovery=False,
                          require_scope=False, scope_id='', action_id='', single_action=False, query_only=False,
                          for_cancel=False):
        from .execution import RunRequest, create_execution_context, validate_id
        from .runtime_lock import resource_lock
        from .session import Event, Session
        import tempfile
        if self.policy is None:
            raise ValueError('No host Policy attached')
        with self._context_lock, ExitStack() as locks:
            if self.home is None:
                self._runtime_temp = tempfile.TemporaryDirectory(prefix='revon-gateway-runtime-')
                self.home = Path(self._runtime_temp.name)
            if discovery:
                return create_execution_context(home=self.home, workspace=self.workspace,
                    registry=self.registry, policy=self.policy, secret_scope=secret_scope, journal=False,
                    capabilities={'computer': self.computer, 'policy_source': 'gateway'})
            if run_id:
                validate_id(run_id)
                if run_id in self._contexts:
                    ctx = self._contexts[run_id]
                    self._check_run_binding(ctx.session.meta, scope_id, action_id, single_action)
                    if task_id and task_id != ctx.run.task_id or parent_run_id and parent_run_id != ctx.run.parent_run_id:
                        raise ValueError('Run identity conflicts with existing task')
                    if require_scope and scope_id:
                        if 'scope_digest' not in ctx.session.meta:
                            raise ValueError('Run is bound to a different protected scope')
                        secret_scope = self.secret_scope(scope_id)
                    if secret_scope is not None and secret_scope is not ctx.secret_scope:
                        raise ValueError('Run is bound to a different protected scope')
                    if (run_id in self._protected_runs and 'scope_digest' not in ctx.session.meta
                            and secret_scope is not ctx.secret_scope):
                        raise ValueError('Protected run requires its original scope')
                    if action_id and run_id in self._single_users:
                        self._single_users[run_id] += 1
                    return ctx
            run = RunRequest(run_id=run_id) if run_id else RunRequest(entry='gateway')
            path = self.home / 'sessions' / 'gateway' / (hashlib.sha256(run.run_id.encode()).hexdigest() + '.jsonl')
            locks.enter_context(resource_lock('session', path))
            recovered = path.exists() and path.stat().st_size > 0
            # Legacy unscoped callers may pre-cancel their next run. A scoped
            # control request can only target a live run owned by its session.
            if for_cancel and (scope_id or recovered):
                raise ValueError('No active run to cancel')
            journal = Session(path)
            if recovered:
                # Only the first record is authoritative for ownership. Opening
                # a Session for writing would scan and possibly repair its tail.
                with path.open('rb') as stream:
                    header = Event.from_line(stream.readline().decode('utf-8'))
                if header.type != 'session_meta' or header.ordinal != 0:
                    raise ValueError('Gateway journal is missing its identity header')
                journal.meta.update(header.data)
                self._check_run_binding(journal.meta, scope_id, action_id, single_action)
                if journal.meta.get('cwd') and Path(journal.meta['cwd']).resolve() != self.workspace.resolve():
                    raise ValueError('Journal belongs to another workspace')
                if task_id and journal.meta.get('task_id') not in {None, task_id}:
                    raise ValueError('Journal task identity mismatch')
                if parent_run_id and journal.meta.get('parent_run_id') not in {None, parent_run_id}:
                    raise ValueError('Journal parent identity mismatch')
                task_id = task_id or journal.meta.get('task_id', '')
                parent_run_id = parent_run_id or journal.meta.get('parent_run_id', '')
                if journal.meta.get('run_id') not in {None, run.run_id}:
                    raise ValueError('Journal run identity mismatch')
            elif scope_id:
                journal.meta['scope_digest'] = hashlib.sha256(scope_id.encode()).hexdigest()
                if single_action:
                    journal.meta['only_action_id'] = action_id
            transient = query_only or recovered
            if not transient and len(self._contexts) >= self.MAX_ACTIVE_RUNS:
                raise ValueError('Gateway active run limit reached')
            if not transient and require_scope and scope_id:
                secret_scope = self.secret_scope(scope_id)
            run = RunRequest(run.run_id, task_id or run.task_id, parent_run_id, entry='gateway')
            journal.meta.update(cwd=str(self.workspace.resolve()), run_id=run.run_id,
                                task_id=run.task_id, parent_run_id=run.parent_run_id)
            ctx = create_execution_context(home=self.home, workspace=self.workspace,
                registry=self.registry, policy=self.policy, run=run, session=journal,
                cancellation=threading.Event(), secret_scope=secret_scope, recovered=recovered,
                capabilities={'computer': self.computer, 'policy_source': 'gateway'})
            if transient:
                return ctx
            # Reserve the run before another gateway sharing this home can
            # dispatch under a different identity, including after a restart.
            with journal:
                journal.sync()
            if single_action:
                self._single_users[run.run_id] = 1
            self._contexts[run.run_id] = ctx
            if secret_scope is not None:
                self._protected_runs.add(run.run_id)
            return ctx

    @staticmethod
    def _check_run_binding(meta, scope_id, action_id, single_action):
        bound = meta.get('only_action_id')
        if 'scope_digest' in meta or bound:
            if not scope_id or hashlib.sha256(scope_id.encode()).hexdigest() != meta.get('scope_digest'):
                raise ValueError('Protected run requires its original scope')
        if bound:
            if action_id and action_id != bound:
                raise ValueError('Run is bound to a different action')
        elif single_action:
            raise ValueError('Existing multi-action run cannot be converted')

    def cancel_run(self, run_id, scope_id):
        # Serialize cancellation with retirement so a late cancel never
        # appends to a completed single-action journal.
        with self._context_lock:
            ctx = self.execution_context(run_id, scope_id=scope_id, for_cancel=True)
            if not ctx.cancellation.is_set():
                ctx.cancellation.set()
                ctx.publish('run_cancel_requested', outcome='cancel_requested')
            return ctx.run

    def release_action_context(self, ctx):
        run_id = ctx.run.run_id
        with self._context_lock:
            if run_id not in self._single_users or self._contexts.get(run_id) is not ctx:
                ctx.session.close()
                return
            self._single_users[run_id] -= 1
            if self._single_users[run_id] == 0:
                try:
                    ctx.session.close()
                finally:
                    del self._single_users[run_id]
                    del self._contexts[run_id]
                    self._protected_runs.discard(run_id)

    def close_runtime(self):
        self.seed_transport.close()
        self.mimo_transport.close()
        self.step_transport.close()
        self.step_records.shutdown(wait=True)
        with self._context_lock:
            for ctx in self._contexts.values():
                ctx.session.close()
            self._contexts.clear()
            self._protected_runs.clear()
            self._single_users.clear()
            if self._runtime_temp is not None:
                self._runtime_temp.cleanup()
                self._runtime_temp = None

    @staticmethod
    def validate_scope_id(identifier):
        if identifier and not re.fullmatch(r'[a-f0-9]{32}', identifier):
            raise ValueError('Invalid secret session identifier')

    def secret_scope(self, identifier):
        from .secrets import SecretScope
        if not identifier:
            return SecretScope()
        self.validate_scope_id(identifier)
        with self._secret_lock:
            now = time.monotonic()
            for key, (stamp, scope) in list(self._secret_scopes.items()):
                if now - stamp > 4 * 3600:
                    scope.close()
                    del self._secret_scopes[key]
            if identifier not in self._secret_scopes:
                if len(self._secret_scopes) >= 256:
                    raise ValueError('Too many active protected sessions')
                self._secret_scopes[identifier] = (now, SecretScope())
            scope = self._secret_scopes[identifier][1]
            self._secret_scopes[identifier] = (now, scope)
            return scope

    def prepare_request(self, payload, *, secret_scope=None):
        from .model import Provider, _plan_and_shape
        if not isinstance(payload, dict):
            raise ValueError("JSON request must be an object")
        from .secrets import SecretScope
        payload = (secret_scope or SecretScope()).protect(dict(payload))
        model = str(payload.get("model") or "")
        model = self.model_map.get(model, model)
        payload["model"] = model
        conf = self.provider_options
        from .request_timing import request_timeout
        request_timeout(conf.get('requestTimeout', 0))
        provider = Provider(
            "gateway", self.upstream, _credential=self._credential, wire=self.upstream_wire,
            default_model=model, vendor=str(conf.get("vendor") or ""),
            model_kind_id=(str(conf.get("modelKindId") or "")
                           if model == conf.get("model", conf.get("defaultModel", "")) else ""),
            model_kind_ids=dict(conf.get("modelKinds") or {}),
            route_capabilities=conf.get("routeCapabilities", {}),
            model_capabilities=conf.get("modelCapabilities", {}),
            request_timeout=conf.get("requestTimeout", 0),
            cache_control=str(conf.get("cacheControl", "auto")),
            expected_calls=int(conf.get("expectedCalls", 2)),
            call_gap_seconds=float(conf.get("callGapSeconds", 60)),
            adapt=bool(conf.get("adapt", True)), think_budget=conf.get("thinkBudget"),
            reasoning_mode=conf.get("reasoningMode", "auto"),
            flex=bool(conf.get("flex", False)), defer=bool(conf.get("defer", False)),
            max_defer_seconds=float(conf.get("maxDeferSeconds", 0)))
        from . import sampling
        sampling.strip_extra_params(payload, model, self.upstream_wire)
        # Ask only supported Chat Completions routes for the trailing usage event.
        from .seed_transport import CHAT_URL
        if (payload.get("stream") and self.upstream_wire == "openai"
                and (provider.profile_for_model(model).id in ("deepseek", "bailian", "mimo", "openai")
                     or (model == "doubao-seed-evolving" and self.upstream + "/chat/completions" == CHAT_URL))):
            payload["stream_options"] = {**(payload.get("stream_options") or {}), "include_usage": True}
        if "reasoning_effort" in payload and "thinking_budget" in payload:
            raise ValueError("reasoning_effort and thinking_budget cannot be combined")
        shaped, plan = _plan_and_shape(payload, payload.get("messages") or [], provider, model,
                                       store=self.cache_warmth, interactive=True)
        return shaped, plan, provider

    def record_usage(self, provider, plan, raw_usage, service_tier=None):
        from .model import _remember_warmth
        from .vendors import normalize_usage
        usage = normalize_usage(provider.profile_for_model(plan.get("model", "")), raw_usage)
        _remember_warmth(provider, plan, usage, store=self.cache_warmth)
        flex = plan.get("execution", {}).get("flex")
        if flex:
            flex["status"] = "confirmed" if service_tier == "flex" else "unconfirmed"
            flex["discount_confirmed"] = service_tier == "flex"
        self.log.write("ADAPT " + json.dumps({"model": plan.get("model"), "plan": plan,
                                             "usage": usage, "service_tier": service_tier,
                                             "invoice_verified": False}, ensure_ascii=False))


def build_handler(cfg: GatewayConfig):
    from .model import BadRequest

    work_slots = threading.BoundedSemaphore(cfg.MAX_HTTP_REQUESTS)
    body_lock = threading.Lock()
    inflight_body_bytes = 0

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "revon-gateway/0.1"
        timeout = cfg.CLIENT_IO_TIMEOUT

        def handle_one_request(self):
            nonlocal inflight_body_bytes
            self._work_slot = False
            self._body_charge = 0
            self._processing = False
            try:
                if getattr(self.server, 'closing', False):
                    self.close_connection = True
                else:
                    super().handle_one_request()
            except OSError:
                if not getattr(self.server, 'closing', False):
                    raise
                self.close_connection = True
            finally:
                if self._body_charge:
                    with body_lock:
                        inflight_body_bytes -= self._body_charge
                if self._work_slot:
                    work_slots.release()
                if self._processing:
                    self.server.end_http_request(self.connection)

        def parse_request(self):
            if not super().parse_request():
                return False
            begin = getattr(self.server, 'begin_http_request', None)
            if begin is not None:
                self._processing = begin(self.connection)
                if not self._processing:
                    self.close_connection = True
                    return False
            path = self.path.partition('?')[0].rstrip('/')
            control = ((self.command == 'GET' and (path in ('', '/health') or
                        re.fullmatch(r'/v1/runs/[^/]+/(?:events|actions/[^/]+)', path)))
                       or (self.command == 'POST' and re.fullmatch(r'/v1/runs/[^/]+/cancel', path)))
            if control:
                return True
            self._work_slot = work_slots.acquire(blocking=False)
            if not self._work_slot:
                self._busy()
            return self._work_slot

        def _busy(self):
            self.close_connection = True
            self._json(503, _GATEWAY_BUSY, retryable=True)
            if self.command == 'POST':
                _finish_refusal(self.connection)

        def log_message(self, fmt, *args):  # keep stderr for our own log only
            return

        # -- helpers ----------------------------------------------------
        def _read_body(self) -> bytes | None:
            nonlocal inflight_body_bytes
            if self.headers.get("Transfer-Encoding"):
                raise ValueError("Transfer-Encoding is not supported; use Content-Length")
            lengths = self.headers.get_all("Content-Length", [])
            if len(lengths) > 1 or (lengths and not lengths[0].strip().isascii()):
                raise ValueError("invalid Content-Length")
            value = lengths[0].strip() if lengths else "0"
            if not value.isdecimal():
                raise ValueError("Content-Length must be a nonnegative integer")
            length = int(value)
            if length > cfg.MAX_BODY_BYTES:
                self.close_connection = True
                self._json(413, {"error": {"type": "request_too_large", "message": "Request body exceeds gateway limit"},
                                 "execution_state": "not_started"})
                _finish_refusal(self.connection)
                return None
            # Reserve before reading or allocating. Keep the charge through dispatch
            # since proxying and parsing may retain the body until the response ends.
            if length:
                capacity = cfg.MAX_INFLIGHT_BODY_BYTES
                if not self._work_slot:
                    # A cancellation's small JSON body still fits when work
                    # requests account for the entire regular body budget.
                    capacity += cfg.CONTROL_CONNECTIONS * 1024
                with body_lock:
                    if inflight_body_bytes + length <= capacity:
                        inflight_body_bytes += length
                        self._body_charge = length
                if not self._body_charge:
                    self._busy()
                    return None
            body = self.rfile.read(length) if length else b""
            if len(body) != length:
                raise ValueError("request body ended before Content-Length")
            return body

        def _json(self, code: int, payload: dict[str, Any], *, retryable: bool | None = None) -> None:
            from .secrets import redact
            payload = redact(payload)
            data = json.dumps(payload, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            if retryable is not None:
                self.send_header("X-Keystone-Retryable", "1" if retryable else "0")
            if code == 503 and retryable:
                self.send_header("Retry-After", "1")
            if self.close_connection:
                self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(data)

        # -- routes -----------------------------------------------------
        def do_GET(self):  # noqa: N802
            route = self.path.split("?")[0].rstrip("/")
            parts = route.split('/')
            if len(parts) == 5 and parts[1:3] == ['v1', 'runs'] and parts[4] == 'events':
                if not cfg.gateway_token:
                    self._json(503, {'error': {'message': 'Configure a Gateway key for execution queries'}})
                    return
                if cfg.gateway_token and self.headers.get('Authorization') != 'Bearer ' + cfg.gateway_token:
                    self._json(401, {'error': {'message': 'Gateway authentication required'}})
                    return
                try:
                    from urllib.parse import urlsplit, parse_qs
                    query = parse_qs(urlsplit(self.path).query)
                    after = int(query.get('after', ['0'])[0])
                    if after < 0:
                        raise ValueError('after must be a nonnegative ordinal')
                    context = cfg.execution_context(parts[3], scope_id=self.headers.get('X-Keystone-Secret-Scope', ''),
                                                    query_only=True)
                    events = [{'type': e.type, 'ordinal': e.ordinal, 'ts': e.ts, **e.data}
                        for e in context.session.replay() if e.type != 'session_meta'
                        and e.data.get('run_id') == parts[3] and e.ordinal > after]
                    page = events[:200]
                    self._json(200, {'protocol_version': PROTOCOL_VERSION, 'run_id': parts[3], 'data': page,
                        'next_after': page[-1]['ordinal'] if page else after, 'has_more': len(events) > 200})
                except ValueError as exc:
                    self._json(400, {'error': {'message': str(exc)}})
                return
            if len(parts) == 6 and parts[1:3] == ['v1', 'runs'] and parts[4] == 'actions':
                if not cfg.gateway_token:
                    self._json(503, {'error': {'message': 'Configure a Gateway key for execution queries'}})
                    return
                if cfg.gateway_token and self.headers.get('Authorization') != 'Bearer ' + cfg.gateway_token:
                    self._json(401, {'error': {'message': 'Gateway authentication required'}})
                    return
                try:
                    context = cfg.execution_context(parts[3], scope_id=self.headers.get('X-Keystone-Secret-Scope', ''),
                                                    query_only=True)
                    result = cfg.action_executor.query(context, parts[5])
                    self._json(200 if result else 404, result or {'error': {'message': 'Unknown action'}})
                except ValueError as exc:
                    self._json(400, {'error': {'message': str(exc)}})
                return
            if route in ("/v1/models", "/models"):
                now = int(time.time())
                self._json(200, {
                    "object": "list",
                    "data": [{"id": m, "object": "model", "created": now, "owned_by": "revon-gateway"}
                             for m in cfg.models],
                })
                cfg.log.write(f"GET {self.path} -> local model list ({len(cfg.models)} ids)")
                return
            if route == "/v1/tools":
                if cfg.registry is None:
                    self._json(404, {"type": "error",
                                     "error": {"type": "not_found",
                                               "message": "tool registry not attached to this gateway"}})
                    return
                if cfg.policy is None:
                    self._json(503, {'error': {'message': 'No host Policy attached'}})
                    return
                discovery = cfg.execution_context(discovery=True)
                specs = discovery.registry.available_specs(discovery.tool_context())
                from .artifact_tools import READERS, available_readers, describe_output
                readers = available_readers(discovery.registry, discovery.policy, allow_approval=True)
                public_readers = ['keystone_' + name for name in readers]
                tools = []
                for spec in specs:
                    if spec.name in READERS and spec.name not in readers:
                        continue
                    props = {}
                    required = []
                    for key, val in (spec.schema or {}).items():
                        # Rich specs carry their own JSON schema (type + description + items).
                        props[key] = (dict(val) if isinstance(val, dict)
                                      else {"type": val, "description": key})
                    required = [k for k, v in (spec.schema or {}).items()
                                if not k.startswith("_")]
                    if spec.name in READERS:
                        required = ['id', 'pattern'] if spec.name == 'artifact_grep' else ['id']
                    if spec.required is not None:
                        required = list(spec.required)
                    tools.append({
                        "type": "function",
                        "function": {
                            "name": f"keystone_{spec.name}",
                            "description": describe_output(spec.description, public_readers),
                            "parameters": {
                                "type": "object",
                                "properties": props,
                                "required": required,
                                "additionalProperties": False,
                            },
                        },
                        "x-keystone-meta": {
                            "read_only": spec.read_only,
                            "deferred": spec.is_deferred,
                            "tags": list(spec.tags),
                        },
                    },
                    )
                self._json(200, {"object": "list", "data": tools, "plugin_policy_version": 1})
                cfg.log.write(f"GET {self.path} -> tool list ({len(tools)} tools)")
                return
            if route in ("/health", ""):
                health: dict[str, Any] = {"ok": True, "upstream": cfg.upstream}
                if cfg.registry is not None:
                    health["tools"] = len(cfg.registry.callable_specs())
                self._json(200, health)
                return
            self._proxy(b"")

        def do_POST(self):  # noqa: N802
            # Optional gateway authentication with rate limiting
            if cfg.gateway_token:
                now = time.time()
                with cfg._auth_lock:
                    # Rate limit: lock out after max_auth_failures consecutive failures
                    if cfg._auth_locked_until > now:
                        self.close_connection = True
                        self._json(429, {"type": "error", "error": {"type": "rate_limit_error",
                                                                  "message": "too many auth failures; locked out"}})
                        cfg.log.write(f"{self.command} {self.path} -> 429 (auth locked out)")
                        return
                    auth = self.headers.get("Authorization", "")
                    if auth != f"Bearer {cfg.gateway_token}":
                        self.close_connection = True
                        cfg._auth_failures += 1
                        if cfg._auth_failures >= cfg.max_auth_failures:
                            cfg._auth_locked_until = now + 30.0  # 30 second lockout
                            cfg.log.write(f"auth locked out after {cfg._auth_failures} failures")
                        self._json(401, {"type": "error", "error": {"type": "authentication_error",
                                                                  "message": "invalid or missing gateway token"}})
                        cfg.log.write(f"{self.command} {self.path} -> 401 (bad gateway token)")
                        return
                    cfg._auth_failures = 0  # reset on success
            route = self.path.split("?")[0].rstrip("/")
            try:
                cfg.validate_scope_id(self.headers.get('X-Keystone-Secret-Scope', ''))
                body = self._read_body()
                if body is None:
                    return
            except (ValueError, OverflowError) as exc:
                self.close_connection = True
                self._json(400, {"error": {"type": "invalid_request_error", "message": str(exc)}})
                return
            parts = route.split('/')
            if len(parts) == 5 and parts[1:3] == ['v1', 'runs'] and parts[4] == 'cancel':
                if not cfg.gateway_token:
                    self._json(503, {'error': {'message': 'Configure a Gateway key for execution control'}})
                    return
                try:
                    run = cfg.cancel_run(parts[3], self.headers.get('X-Keystone-Secret-Scope', ''))
                    self._json(200, {'run_id': run.run_id, 'task_id': run.task_id,
                        'outcome': 'cancel_requested', 'protocol_version': PROTOCOL_VERSION})
                except ValueError as exc:
                    self._json(400, {'error': {'message': str(exc)}})
                return
            if route == "/v1/tools/call":
                self._tool_call(body)
                return
            if route in {"/v1/changes/review", "/v1/changes/revert"}:
                self._changes(body, restore=route.endswith('/revert'))
                return
            self._proxy(body)

        def _changes(self, body, *, restore=False):
            """Host-only UI control; never a model-callable tool or Git reset."""
            from .change_review import ChangeReviewStore
            from .secrets import redact
            if cfg.registry is None or cfg.policy is None:
                self._json(503, {'error': {'message': '工具桥未启用，无法审查或回退修改'}})
                return
            context = None
            try:
                payload = json.loads(body)
                if not isinstance(payload, dict):
                    raise ValueError('body must be an object')
                context = cfg.execution_context(discovery=True)
                tc = context.tool_context()
                def authorize(name, args):
                    denial = context.registry.authorize(name, args, tc)
                    if denial is not None:
                        raise PermissionError(denial.error or '当前网关权限禁止此操作')
                store = ChangeReviewStore(cfg.home, cfg.workspace)
                ids = payload.get('change_ids')
                result = store.revert(ids, authorize) if restore else store.review(ids, authorize)
                self._json(200, {'ok': True, **result})
            except (ValueError, TypeError, KeyError, OSError) as exc:
                self._json(409 if restore else 400, {'error': {'message': str(redact(str(exc)))}})
            finally:
                if context is not None:
                    context.secret_scope.close()

        def _tool_call(self, body: bytes) -> None:
            """Execute one revon tool through the full policy gate.

            Body: {"name": "read_file", "arguments": {"path": "x.py"}}
            The name may arrive with or without the keystone_ prefix.
            """
            from .execution import ActionRequest

            if cfg.registry is None:
                self._json(404, {"type": "error",
                                 "error": {"type": "not_found",
                                           "message": "tool registry not attached"}})
                return
            try:
                payload = json.loads(body.decode("utf-8", "replace") or "{}")
            except json.JSONDecodeError as exc:
                self._json(400, {"type": "error",
                                 "error": {"type": "invalid_request_error",
                                           "message": f"bad json: {exc}"}})
                return
            if not isinstance(payload, dict):
                self._json(400, {"error": {"type": "invalid_request_error", "message": "body must be an object"}})
                return
            if payload.get('protocol_version', PROTOCOL_VERSION) != PROTOCOL_VERSION:
                self._json(400, {'error': {'message': 'Unsupported action protocol'}})
                return
            name = str(payload.get("name", "")).strip()
            if name.startswith("keystone_"):
                name = name[len("keystone_"):]
            arguments = payload.get("arguments") or {}
            if not isinstance(arguments, dict):
                self._json(400, {"type": "error",
                                 "error": {"type": "invalid_request_error",
                                           "message": "'arguments' must be an object"}})
                return
            # deferred tools must be activated before use; do it implicitly so
            # remote callers don't need a separate activation round-trip, but
            # log it (activation widens the session surface).
            spec = None
            for s in cfg.registry.all_specs():
                if s.name == name:
                    spec = s
                    break
            if spec is None:
                self._json(404, {"type": "error",
                                 "error": {"type": "not_found", "message": f"unknown tool: {name}"}})
                return
            if cfg.policy is None:
                # fail-closed: a gateway started without a policy must not
                # execute tools under invented default permissions
                self._json(503, {"type": "error",
                                 "error": {"type": "api_error",
                                           "message": "tool bridge disabled: no policy attached "
                                                      "(start gateway with --registry/--profile so the "
                                                      "bridge inherits the real permission config)"}})
                return
            try:
                scope_id = self.headers.get('X-Keystone-Secret-Scope', '')
                single_action = payload.get('single_action', False)
                if type(single_action) is not bool or (single_action and
                        not (scope_id and payload.get('run_id') and payload.get('action_id'))):
                    raise ValueError('Single-action requests require an explicit run, action and protected scope')
                request = ActionRequest(name, arguments, **({'action_id': payload['action_id']} if 'action_id' in payload else {}))
                context = cfg.execution_context(payload.get('run_id', ''), payload.get('task_id', ''),
                    payload.get('parent_run_id', ''),
                    require_scope=True, single_action=single_action, scope_id=scope_id, action_id=request.action_id)
            except ValueError as exc:
                self._json(400, {'error': {'type': 'invalid_request_error', 'message': str(exc)}})
                return
            try:
                self._execute_tool_call(payload, context, request, spec)
            finally:
                cfg.release_action_context(context)

        def _execute_tool_call(self, payload, context, request, spec):
            name, arguments = request.name, request.arguments
            if context.recovered and not cfg.gateway_token and 'scope_digest' not in context.session.meta:
                self._json(503, {'error': {'message': 'Configure a Gateway key to recover unscoped execution history'}})
                return
            if context.recovered and cfg.action_executor.query(context, request.action_id) is None:
                # Another gateway may still own the live run. Even a denial
                # would reserve this action ID if appended to its journal.
                if context.session.meta.get('only_action_id'):
                    self._json(409, {'error': {'message': 'Reserved action has no recorded outcome; query its receipt'}})
                else:
                    from .execution import ActionResult
                    from .tools import ToolResult
                    denied = ToolResult(False, error='Recovered run is evidence only; create a new run with current grants',
                        meta={'authorization': 'deny', 'error_code': 'recovery_requires_new_run', 'execution_state': 'not_started'})
                    self._json(200, ActionResult.from_tool(context, request, denied).as_dict())
                return
            if spec.is_deferred:
                context.registry.activate(name)
            policy_names = ()
            plugin_context = payload.get("plugin_context")
            if "plugin_context" in payload:
                try:
                    capability = {"read_file": "repo.read", "list_dir": "repo.read",
                                  "write_file": "repo.write", "edit_file": "repo.write"}.get(name)
                    limits = {"id": 128, "tool": 64, "capability": 64,
                              "fingerprint": 64, "workspace": 8192, "session": 256}
                    if (not isinstance(plugin_context, dict) or set(plugin_context) != set(limits)
                            or any(not isinstance(plugin_context[k], str) or len(plugin_context[k]) > limit
                                   for k, limit in limits.items())
                            or not re.fullmatch(r"[\w-]{1,128}", plugin_context["id"])
                            or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]{0,63}", plugin_context["tool"])
                            or not re.fullmatch(r"[0-9a-f]{64}", plugin_context["fingerprint"])
                            or capability is None or plugin_context["capability"] != capability):
                        raise ValueError("invalid or unsupported plugin capability context")
                    scope = Path(plugin_context["workspace"]).resolve()
                    path_arg = arguments.get("path")
                    if (not scope.is_relative_to(cfg.workspace.resolve()) or not isinstance(path_arg, str)
                            or not Path(path_arg).is_absolute() or not Path(path_arg).resolve().is_relative_to(scope)):
                        raise ValueError("plugin workspace/path exceeds gateway workspace")
                except (ValueError, OSError) as exc:
                    self._json(400, {"error": {"type": "invalid_request_error", "message": str(exc)}})
                    return
                policy_names = (plugin_context["tool"],
                    f"plugin:{plugin_context['id']}:{plugin_context['tool']}", capability)

            def authorize_dispatch(tool_context):
                from dataclasses import replace
                from .policy import Decision
                from .tools import ToolResult
                policy, current_registry, computer = cfg.policy, cfg.registry, cfg.computer
                if policy is None or current_registry is None:
                    return ToolResult(False, error='Gateway tool access was revoked', meta={
                        'error_code': 'policy_denied', 'authorization': 'deny', 'execution_state': 'not_started'})
                if policy_names:
                    if not Path(path_arg).resolve().is_relative_to(scope):
                        return ToolResult(False, error='Tool path no longer belongs to the plugin workspace', meta={
                            'authorization': 'deny', 'execution_state': 'not_started', 'plugin_policy_checked': True})
                    policies = (policy,) if policy is context.policy else (context.policy, policy)
                    decisions = {p.resolve_ask(p.evaluate(n, args=arguments, touching=[path_arg]))
                                 for p in policies for n in policy_names}
                    if decisions != {Decision.ALLOW}:
                        decision = Decision.DENY if Decision.DENY in decisions else Decision.ASK
                        return ToolResult(False, error=f'plugin denied or awaiting approval by policy: {policy_names[1]}',
                            meta={'authorization': decision.value, 'requires_approval': decision is Decision.ASK,
                                  'plugin_policy_checked': True, 'execution_state': 'not_started'})
                if spec.is_deferred:
                    current_registry = current_registry.clone()
                    current_registry.activate(name)
                # An exact host approval belongs to the policy that issued it.
                # A replacement host policy evaluates the request afresh.
                current = replace(tool_context,
                    policy=tool_context.policy if policy is context.policy else policy,
                    extras={**tool_context.extras, 'registry': current_registry, 'computer': computer})
                if name in {'computer_observe', 'computer_act'} and context.capabilities.get('computer') is not computer:
                    return ToolResult(False, error='Computer target capability changed; create a new run',
                        meta={'error_code': 'capability_changed', 'execution_state': 'not_started', 'authorization': 'deny'})
                denial = current_registry.authorize(name, arguments, current)
                if denial is not None and policy_names:
                    denial.meta['plugin_policy_checked'] = True
                return denial

            cfg.log.write(f"TOOLCALL {name} run={context.run.run_id} action={request.action_id}")
            try:
                preflight = authorize_dispatch(context.tool_context())
                if policy_names:
                    decision = preflight.meta.get('authorization', 'deny') if preflight is not None else 'allow'
                    cfg.log.write(f"PLUGINTOOL {policy_names[1]} capability={capability} decision={decision}")
                result = cfg.action_executor.execute(context, request, preflight=preflight,
                                                     authorize_dispatch=authorize_dispatch).as_dict()
                if plugin_context is not None:
                    result['meta']['plugin_policy_checked'] = True
                self._json(200, result)
            except (ConnectionError, BrokenPipeError):
                # The action result is already durable. A disconnected client
                # queries the identity; a second response cannot restore its socket.
                pass
            except Exception as exc:
                # A durable intent may already exist. Query its identity; never
                # turn a lost journal acknowledgement into an automatic retry.
                self._json(500, {'ok': False, 'error': f'{type(exc).__name__}: {exc}',
                    'meta': {'run_id': context.run.run_id, 'task_id': context.run.task_id,
                        'action_id': request.action_id, 'execution_state': 'unknown',
                        'outcome': 'unknown', 'error_code': 'journal_failure'}})

        def _opencode_headers(self, url):
            from .opencode import request_headers
            session = self.headers.get('X-Revon-Conversation') or self.headers.get('X-Keystone-Secret-Scope')
            return request_headers(url, session)

        def _proxy(self, body: bytes) -> None:
            self._upstream_started = False
            payload = {}
            scope = cfg.secret_scope(self.headers.get('X-Keystone-Secret-Scope', ''))
            if scope.protect_text(self.path) != self.path:
                self._json(400, {'error': {'message': 'Secrets must not be placed in request URLs'}})
                return
            if body:
                try:
                    payload = json.loads(body)
                    if not isinstance(payload, dict): raise ValueError('Request body must be a JSON object')
                    body = json.dumps(scope.protect(payload), ensure_ascii=False).encode('utf-8')
                except (ValueError, TypeError) as exc:
                    self._json(400, {'error': {'message': str(exc)}})
                    return
            translating = cfg.upstream_wire == "openai" and self.path.split("?")[0].rstrip("/").endswith("/messages")
            if translating:
                self._proxy_translated(body)
                return

            # 客户端请求的是「友好模型名」（如 mimo），上游只认真实 id
            # （如 mimo-v2.6-flash）。有映射就改写请求体里的 model。
            body = self._apply_model_map(body)
            plan = provider = None
            responses = False
            google = cfg.upstream_wire == 'google'
            from . import google_native, openai_responses
            if google and self.path.split('?')[0].rstrip('/') != '/v1/chat/completions':
                self._json(400, {'error': {'message': 'Google upstream accepts Chat Completions on this gateway'}})
                return
            if self.path.split("?")[0].rstrip("/").endswith(("/chat/completions", "/messages")):
                try:
                    payload, plan, provider = cfg.prepare_request(json.loads(body),
                        secret_scope=cfg.secret_scope(self.headers.get('X-Keystone-Secret-Scope', '')))
                    responses = (self.path.split("?")[0].rstrip("/").endswith("/chat/completions")
                                 and openai_responses.uses_responses(payload, provider))
                    if responses:
                        response_scope = openai_responses.replay_scope(provider, payload["model"])
                        upstream_payload = openai_responses.to_request(payload, response_scope)
                        plan["execution"]["transport"] = "responses"
                    else:
                        upstream_payload = openai_responses.strip_replay(payload)
                        if google:
                            upstream_payload = google_native.to_request(upstream_payload)
                            google_url = google_native.endpoint(cfg.upstream, payload['model'], payload.get('stream', False))
                            plan["execution"]["transport"] = "generateContent"
                    body = json.dumps(upstream_payload, ensure_ascii=False).encode("utf-8")
                except (BadRequest, ValueError, TypeError, KeyError) as exc:
                    self._json(400, {"error": {"message": str(exc)}})
                    return

            # self.path 是客户端的 OpenAI 兼容路径（/v1/chat/completions），
            # 这个 /v1 是 gateway 自己的协议前缀，upstream 通常没有它——
            # 但有些上游（bigmodel.cn/api/coding/paas/v4）的 chat 端点确实在
            # 末尾不是 /v1；为避免 /v4/v1/chat/completions 这种双前缀，总是剥掉。
            stripped = self.path
            if stripped.startswith("/v1/"):
                stripped = stripped[len("/v1"):]
            url = openai_responses.endpoint(provider) if responses else cfg.api_base + stripped
            if google:
                url = google_url
            headers = {k: v for k, v in self.headers.items()
                       if k.lower() in {'content-type', 'accept', 'user-agent', 'anthropic-version', 'anthropic-beta'}}
            headers.pop("Authorization", None)
            headers.pop("x-api-key", None)
            if cfg.upstream_wire == "anthropic":
                headers["x-api-key"] = cfg._credential._header(url, wire='anthropic')['x-api-key']
                headers["anthropic-version"] = headers.get("anthropic-version", "2023-06-01")
            else:
                headers.update(cfg._credential._header(url, wire=cfg.upstream_wire))
            headers["accept-encoding"] = "identity"
            headers.update(self._opencode_headers(url))

            cfg.log.write(f"{self.command} {self.path} -> {url} (bytes={len(body)})")
            request = urllib.request.Request(url, data=body or None, headers=headers, method=self.command)
            first_deadline = None
            timings = {}
            try:
                from .request_timing import (request_timeout, seed_stream_limits, step_work_stream_limits,
                                             SEED_OFFICE_PROGRESS_TIMEOUT)
                from .seed_transport import AGENT_PLAN_CHAT_URL, CHAT_URL, MIMO_CHAT_URL
                timeout = request_timeout(cfg.provider_options.get('requestTimeout', 0))
                seed = (url == CHAT_URL and self.command == 'POST' and provider is not None
                        and provider.wire == 'openai' and payload.get('model') == 'doubao-seed-evolving')
                wait_policy = self.headers.get('X-Revon-Stream-Wait')
                from .provider_requests import open_recorded, StreamRecord
                from .stepfun import response_filter
                normalize = response_filter(provider, payload.get("model"))
                step_stream = (normalize is not None and cfg.proxy == '' and self.command == 'POST'
                               and url == cfg.step_transport.url and payload.get('stream') is True)
                startup_limit = idle_limit = None
                wait_source = 'Step Work' if step_stream else f'Seed {wait_policy}'
                if step_stream:
                    startup_limit, idle_limit = step_work_stream_limits(payload, wait_policy, timeout)
                elif self.command == 'POST' and provider is not None and provider.wire == 'openai':
                    startup_limit, idle_limit = seed_stream_limits(url, payload, wait_policy, timeout)
                header_timeout = startup_limit or timeout
                if startup_limit is not None:
                    first_deadline = time.monotonic() + startup_limit
                stream_complete = False
                mimo_route = None
                if url == MIMO_CHAT_URL and self.command == 'POST' and provider and provider.wire == 'openai':
                    mimo_route = cfg.mimo_transport.route(provider._credential._account_fingerprint, cfg.proxy)
                if mimo_route is not None:
                    opener, options = cfg.mimo_transport.open, {'timings': timings, 'route': mimo_route}
                elif step_stream:
                    opener, options = cfg.step_transport.open, {
                        'timings': timings, 'route': ('', provider._credential._account_fingerprint),
                        'can_reuse': lambda: stream_complete and not timings.get('expired')}
                elif seed and not cfg.proxy:
                    opener, options = cfg.seed_transport.open, {'timings': timings}
                else:
                    opener, options = open_upstream, {'proxy': cfg.proxy}
                    if not cfg.proxy and url == AGENT_PLAN_CHAT_URL and self.command == 'POST':
                        options.update(first_progress_deadline=first_deadline, timings=timings)
                is_model_request = self.command == 'POST' and self.path.split('?')[0].rstrip('/').endswith(
                    ('/chat/completions', '/messages', '/responses'))
                record = StreamRecord(cfg.step_records) if step_stream else None
                with open_recorded(opener, request, home=cfg.home if is_model_request else None,
                                   provider_id=cfg.provider_options.get('providerId'), base_url=cfg.upstream,
                                   stream_record=record,
                                   source='gateway', timeout=header_timeout, **options) as response, ExitStack() as stream_scope:
                    from .request_execution import UsageObserver
                    from .secret_http import response_socket
                    if first_deadline is not None:
                        elapsed = time.monotonic() - (first_deadline - header_timeout)
                        if not step_stream:
                            cfg.log.write(f"{wait_source} received headers after {elapsed:.3f}s")
                        sock = response_socket(response)
                        if sock is not None:
                            sock.settimeout(timeout)
                    observer = UsageObserver()
                    ctype = response.headers.get("content-type", "")
                    watch = None
                    if step_stream:
                        from .stepfun import StreamWatch
                        watch = stream_scope.enter_context(StreamWatch(response_socket(response), timings, first_deadline))
                    if "text/event-stream" in ctype:
                        self.send_response(response.status)
                        self.send_header("Content-Type", ctype)
                        if step_stream:
                            self.send_header("Server-Timing", cfg.step_transport.server_timing(timings))
                        elif timings:
                            self.send_header("Server-Timing", timings.get('mimo_connection') or timings['seed_connection'])
                        # close on completion, otherwise the client waits for the stream to end forever
                        self.send_header("Cache-Control", "no-cache")
                        self.send_header("Connection", "close")
                        self.close_connection = True
                        self.end_headers()
                        self._upstream_started = True
                        from .secret_http import SecretSSEFilter, iter_model_sse
                        fence = SecretSSEFilter(normalize_event=normalize)
                        progress_timeout = (SEED_OFFICE_PROGRESS_TIMEOUT if seed and
                            self.headers.get('X-Keystone-Retryable-Office') == '1' else None)
                        if google:
                            chunks = google_native.stream_chat(response, payload["model"])
                        elif responses:
                            chunks = openai_responses.stream_chat(response, payload["model"], response_scope)
                        else:
                            chunks = iter_model_sse(response, expected_choices=(payload or {}).get('n', 1),
                                                    progress_timeout=idle_limit or progress_timeout,
                                                    first_progress_deadline=first_deadline,
                                                    require_productive_delta=idle_limit is not None, watch=watch)
                        for chunk in chunks:
                            if step_stream and chunk.startswith(b'data:') and chunk[5:].strip() == b'[DONE]':
                                record.wait()
                                stream_complete = True
                            observer.feed(chunk)
                            self.wfile.write(fence.feed(chunk))
                            self.wfile.flush()
                        self.wfile.write(fence.finish())
                        self.wfile.flush()
                    else:
                        from .secrets import redact
                        from .secret_http import redact_response
                        data = redact_response(watch.read(response) if watch else response.read(), normalize_event=normalize)
                        if responses:
                            data = json.dumps(openai_responses.to_chat(json.loads(data), response_scope),
                                              ensure_ascii=False).encode("utf-8")
                        elif google:
                            data = json.dumps(google_native.to_chat(json.loads(data), payload["model"]),
                                              ensure_ascii=False).encode("utf-8")
                        try:
                            observer.observe(json.loads(data))
                        except (ValueError, UnicodeDecodeError):
                            pass
                        self.send_response(response.status)
                        self.send_header("Content-Type", ctype)
                        self.send_header("Content-Length", str(len(data)))
                        self.end_headers()
                        self.wfile.write(data)
                    if provider is not None:
                        cfg.record_usage(provider, plan, observer.usage, observer.service_tier)
            except urllib.error.HTTPError as exc:
                from .secrets import redact
                from .secret_http import redact_response
                data = redact_response(exc.read())
                cfg.log.write(f"upstream HTTP {exc.code}: {data[:300]!r}")
                self.send_response(exc.code)
                self.send_header("Content-Type", exc.headers.get("content-type", "application/json"))
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except Exception as exc:
                if first_deadline is not None and not self._upstream_started:
                    elapsed = time.monotonic() - (first_deadline - header_timeout)
                    cfg.log.write(f"{wait_source} interrupted before streaming after {elapsed:.3f}s")
                connect = timings.get('seed_connection')
                if connect and 'seed_connect_attempts' in timings:
                    cfg.log.write(f"Seed connection: {connect}, handshake attempts={timings['seed_connect_attempts']}")
                cfg.log.write(f"upstream error: {exc!r}")
                self._upstream_failure(exc)
            finally:
                if 'step_connection' in timings:
                    cfg.log.write(f"Step connection: {timings['step_connection']}, "
                                  f"handshakes={timings.get('step_connect_attempts', 0)}, "
                                  f"send_ms={timings.get('send_ms')}, header_wait_ms={timings.get('header_wait_ms')}, "
                                  f"first_line_ms={timings.get('first_line_ms')}, first_delta_ms={timings.get('first_delta_ms')}, "
                                  f"complete={stream_complete}")

        def _upstream_failure(self, exc):
            from .secrets import redact
            from .request_timing import transient_disconnect
            payload = {"type": "error", "error": {"type": "api_error", "code": "keystone_upstream_failure",
                       "retryable": transient_disconnect(exc), "message": redact(str(exc))}}
            if getattr(self, "_upstream_started", False):
                # HTTP headers cannot be sent twice after streaming starts.
                self.close_connection = True
                try:
                    self.wfile.write(("data: " + json.dumps(payload) + "\n\n").encode())
                    self.wfile.flush()
                except OSError:
                    pass  # client already disconnected
            else:
                self._json(502, payload, retryable=payload["error"]["retryable"])

        # -- anthropic client in, openai upstream ------------------------
        def _apply_model_map(self, body: bytes) -> bytes:
            """按 cfg.model_map 把请求体里的 model 换成上游真实名；无映射则原样返回。"""
            if not body or not cfg.model_map:
                return body
            if "json" not in (self.headers.get("Content-Type") or "").lower():
                return body
            try:
                payload = json.loads(body.decode("utf-8", "replace") or "{}")
            except (ValueError, UnicodeDecodeError):
                return body
            if not isinstance(payload, dict):
                return body
            requested = payload.get("model")
            if requested is None:
                return body
            mapped = cfg.model_map.get(str(requested))
            if not mapped or mapped == requested:
                return body
            payload["model"] = mapped
            cfg.log.write(f"MODEL-MAP {requested} -> {mapped}")
            return json.dumps(payload, ensure_ascii=False).encode("utf-8")

        def _proxy_translated(self, body: bytes) -> None:
            self._upstream_started = False
            from . import openai_responses
            from .wire import OpenAIStreamTranslator, anthropic_to_openai_request, openai_to_anthropic_response

            try:
                payload = json.loads(body.decode("utf-8", "replace") or "{}")
            except json.JSONDecodeError as exc:
                self._json(400, {"type": "error", "error": {"type": "invalid_request_error",
                                                              "message": f"bad json: {exc}"}})
                return

            requested = str(payload.get("model", ""))
            upstream_payload = anthropic_to_openai_request(payload, cfg.model_map)
            try:
                upstream_payload, plan, provider = cfg.prepare_request(upstream_payload,
                    secret_scope=cfg.secret_scope(self.headers.get('X-Keystone-Secret-Scope', '')))
                responses = openai_responses.uses_responses(upstream_payload, provider)
                model = upstream_payload["model"]
                if responses:
                    scope = openai_responses.replay_scope(provider, model)
                    upstream_payload = openai_responses.to_request(upstream_payload, scope)
                    plan["execution"]["transport"] = "responses"
            except (BadRequest, ValueError, TypeError, KeyError) as exc:
                self._json(400, {"error": {"message": str(exc)}})
                return
            url = openai_responses.endpoint(provider) if responses else cfg.api_base + "/chat/completions"
            headers = {
                "content-type": "application/json",
                **cfg._credential._header(url, wire='openai'),
                **self._opencode_headers(url),
                "accept-encoding": "identity",
            }
            cfg.log.write(f"TRANSLATE {requested} -> {upstream_payload.get('model')} @ {url} "
                          f"(messages={len(upstream_payload.get('messages', []))}, "
                          f"tools={len(upstream_payload.get('tools', []) or [])}, "
                          f"stream={bool(upstream_payload.get('stream'))})")

            request = urllib.request.Request(
                url, data=json.dumps(upstream_payload, ensure_ascii=False).encode(),
                headers=headers, method="POST")
            try:
                from .request_timing import request_timeout
                from .provider_requests import open_recorded
                with open_recorded(open_upstream, request, home=cfg.home, provider_id=cfg.provider_options.get('providerId'),
                                   base_url=cfg.upstream, source='gateway', timeout=request_timeout(provider.request_timeout),
                                   proxy=cfg.proxy) as response:
                    if not upstream_payload.get("stream"):
                        from .secrets import redact
                        raw = redact(json.loads(response.read().decode("utf-8", "replace")))
                        if responses:
                            raw = openai_responses.to_chat(raw, scope)
                        cfg.record_usage(provider, plan, raw.get("usage"), raw.get("service_tier"))
                        translated = openai_to_anthropic_response(raw, requested)
                        cfg.log.write(f"TRANSLATE reply ok: stop={translated['stop_reason']} "
                                      f"blocks={len(translated['content'])}")
                        self._json(200, translated)
                        return

                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "close")
                    self.close_connection = True
                    self.end_headers()
                    self._upstream_started = True
                    translator = OpenAIStreamTranslator(requested)
                    from .request_execution import UsageObserver
                    observer = UsageObserver()
                    from .secret_http import SecretSSEFilter, iter_model_sse
                    from .stepfun import response_filter
                    fence = SecretSSEFilter(normalize_event=response_filter(provider, model))
                    chunks = (openai_responses.stream_chat(response, model, scope) if responses else
                              iter_model_sse(response, expected_choices=upstream_payload.get('n', 1)))
                    for raw_line in chunks:
                        observer.feed(raw_line)
                        safe_lines = fence.feed(raw_line).decode('utf-8', 'replace').splitlines()
                        for safe_line in safe_lines:
                            for event in translator.feed(safe_line):
                                self.wfile.write(event.encode())
                                self.wfile.flush()
                    for safe_line in fence.finish().decode('utf-8', 'replace').splitlines():
                        for event in translator.feed(safe_line):
                            self.wfile.write(event.encode())
                            self.wfile.flush()
                    for event in translator.finish():
                        self.wfile.write(event.encode())
                        self.wfile.flush()
                    cfg.log.write(f"TRANSLATE stream done: stop={translator.finish_reason} "
                                  f"tools={len(translator.tool_calls)}")
                    cfg.record_usage(provider, plan, observer.usage, observer.service_tier)
            except urllib.error.HTTPError as exc:
                from .secrets import redact
                from .secret_http import redact_response
                data = redact_response(exc.read())
                cfg.log.write(f"upstream HTTP {exc.code}: {data[:300]!r}")
                self._json(exc.code, {"type": "error", "error": {"type": "api_error",
                                                                 "message": data.decode("utf-8", "replace")[:400]}})
            except Exception as exc:
                cfg.log.write(f"translate error: {exc!r}")
                self._upstream_failure(exc)

    return Handler


def serve(cfg: GatewayConfig) -> ThreadingHTTPServer:
    connections = set()
    processing = set()
    state = threading.Condition()
    busy_body = json.dumps(_GATEWAY_BUSY).encode()
    busy_reply = (b"HTTP/1.1 503 Service Unavailable\r\nRetry-After: 1\r\nX-Keystone-Retryable: 1\r\n"
                  b"Connection: close\r\nContent-Type: application/json\r\nContent-Length: "
                  + str(len(busy_body)).encode() + b"\r\n\r\n" + busy_body)

    class RuntimeServer(ThreadingHTTPServer):
        request_queue_size = max(128, cfg.MAX_HTTP_REQUESTS + cfg.CONTROL_CONNECTIONS)
        closing = False

        def verify_request(self, request, client_address):
            with state:
                if not self.closing and len(connections) < cfg.MAX_HTTP_REQUESTS + cfg.CONTROL_CONNECTIONS:
                    connections.add(request)
                    return True
            # No request worker or tool has started. Keep the accept loop responsive.
            try:
                # Some Windows clients send headers and body separately. Wait
                # for the HTTP request to begin before replying on the raw socket.
                request.settimeout(.05)
                if not request.recv(1, socket.MSG_PEEK):
                    return False
                request.sendall(busy_reply)
                _finish_refusal(request)
            except OSError:
                pass
            return False

        def shutdown_request(self, request):
            try:
                super().shutdown_request(request)
            finally:
                with state:
                    connections.discard(request)
                    state.notify_all()

        def begin_http_request(self, request):
            with state:
                if self.closing:
                    return False
                processing.add(request)
                return True

        def end_http_request(self, request):
            with state:
                processing.discard(request)

        def server_close(self):
            with state:
                self.closing = True
                idle = connections - processing
            super().server_close()
            # On Windows shutdown() alone won't wake an already-blocked recv,
            # and makefile() holds a reference past socket.close(). Release
            # only idle descriptors; let dispatched requests deliver their reply.
            for client in idle:
                try:
                    client.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                fd = client.detach()
                if fd != -1:
                    socket.close(fd)
            with state:
                state.wait_for(lambda: not connections)
            cfg.close_runtime()
    server = RuntimeServer(("127.0.0.1", cfg.port), build_handler(cfg))
    cfg.log.write(f"listening on http://127.0.0.1:{cfg.port} -> {cfg.upstream}")
    return server


__all__ = ["GatewayConfig", "GatewayLog", "build_handler", "serve"]

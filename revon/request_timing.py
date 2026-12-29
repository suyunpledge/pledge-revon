"""Shared model wait policy. Timeouts are socket inactivity limits, not run TTLs."""
from __future__ import annotations

import errno
import http.client
import math
import socket
import ssl
import urllib.error
from contextlib import contextmanager
from contextvars import ContextVar
from time import perf_counter

MODEL_RESPONSE_TIMEOUT = 600.0
GATEWAY_RESPONSE_GRACE = 60.0
METADATA_RESPONSE_TIMEOUT = 10.0
TOOL_RESPONSE_TIMEOUT = 90.0
STREAM_FINISH_GRACE = 5.0
# First, retryable Seed Office continuations get this long between productive SSE
# deltas. The next attempt keeps the provider's ordinary inactivity limit.
SEED_OFFICE_PROGRESS_TIMEOUT = 30.0
# A retryable Agent Plan tool continuation can wait this long for its first
# useful delta. After that, only gaps in useful output are bounded.
SEED_CONTINUATION_FIRST_PROGRESS_TIMEOUT = 30.0
SEED_INITIAL_FIRST_PROGRESS_TIMEOUT = 60.0
SEED_STREAM_IDLE_TIMEOUT = 45.0
# Internal desktop-to-gateway opt-in for low-effort, local-function Step Work.
# A retry must not fall back to the ordinary 600s inactivity timeout.
STEP_WORK_WAIT = 'step-work'
STEP_WORK_PROGRESS_TIMEOUT = 40.0


def step_work_stream_limits(payload, policy, timeout):
    """Called only for the verified Step Plan transport. Never cap total generation time."""
    tools = payload.get('tools')
    model = payload.get('model')
    # Step 5 uses the desktop's ordinary stream markers in both Chat and Work.
    # Bound waits for progress, not the model's configured output capacity.
    eligible = (model == 'step-3.7-flash' and policy == STEP_WORK_WAIT
                or model == 'step-5' and policy in ('initial', 'continuation', 'idle'))
    if (not eligible or payload.get('reasoning_effort') != 'low' or payload.get('stream') is not True
            or not isinstance(tools, list) or not tools
            or any(not isinstance(t, dict) or t.get('type') != 'function' for t in tools)):
        return None, None
    limit = min(timeout, STEP_WORK_PROGRESS_TIMEOUT)
    return limit, limit


def seed_stream_limits(url, payload, policy, timeout):
    """Return startup and inter-delta limits for replayable local-function requests."""
    from .seed_transport import AGENT_PLAN_CHAT_URL
    if (url != AGENT_PLAN_CHAT_URL or policy not in ('initial', 'continuation', 'idle')
            or payload.get('stream') is not True or not str(payload.get('model')).startswith('doubao-seed-')
            or any(not isinstance(tool, dict) or tool.get('type') != 'function' for tool in payload.get('tools') or [])):
        return None, None
    idle = min(timeout, SEED_STREAM_IDLE_TIMEOUT)
    if policy == 'initial':
        return min(timeout, SEED_INITIAL_FIRST_PROGRESS_TIMEOUT), idle
    messages = payload.get('messages') or []
    if policy == 'continuation' and messages and messages[-1].get('role') == 'tool':
        return min(timeout, SEED_CONTINUATION_FIRST_PROGRESS_TIMEOUT), idle
    return None, idle


# Scoped to one desktop Coding worker. Routers shared with planners and child
# sessions never inherit another task's socket or timing observer.
coding_request = ContextVar('coding_request', default=None)
coding_resume_task = ContextVar('coding_resume_task', default=None)
_retry_observer = ContextVar('model_retry_observer', default=None)


@contextmanager
def observe_model_retries(observer):
    token = _retry_observer.set(observer)
    try:
        yield
    finally:
        _retry_observer.reset(token)


@contextmanager
def timed_model_retry(wait_seconds, cancel_event, **fields):
    """Report actual backoff even when cancellation interrupts a planned wait."""
    observer = _retry_observer.get()
    if observer is None:
        desktop = coding_request.get()
        observer = desktop[1] if desktop else None
    if observer is None:
        yield
        return
    start = perf_counter()
    try:
        yield
    finally:
        elapsed_ms = round((perf_counter() - start) * 1000, 3)
        observer(type='model_retry_wait', wait_seconds=wait_seconds, elapsed_ms=elapsed_ms,
                 cancelled=bool(cancel_event is not None and cancel_event.is_set()), **fields)


@contextmanager
def coding_requests(observer, *, resume_task=None):
    from .seed_transport import MimoTransport, SeedTransport
    pool, mimo = SeedTransport(), MimoTransport()
    token = coding_request.set((pool, observer, mimo))
    resume_token = coding_resume_task.set(resume_task)
    try:
        yield
    finally:
        coding_resume_task.reset(resume_token)
        coding_request.reset(token)
        pool.close()
        mimo.close()


def publish_coding_usage(completion, *, executor=True):
    scope = coding_request.get()
    if scope and scope[1]:
        for row in getattr(completion, 'requests', ()):
            budget = (row.get('plan') or {}).get('request_budget') or {}
            scope[1](type='model_request_usage', model=row.get('model') or '',
                     usage=row.get('usage') or {}, context_window=budget.get('context_window'),
                     executor=executor and row.get('stage') != 'integrate')


def request_timeout(value=0, *, default=MODEL_RESPONSE_TIMEOUT):
    """Zero/None inherits the host default; explicit positive limits are honored."""
    if value is None:
        return float(default)
    if isinstance(value, bool):
        raise ValueError('requestTimeout must be a finite nonnegative number of seconds')
    try:
        seconds = float(value)
    except (ValueError, TypeError, OverflowError):
        raise ValueError('requestTimeout must be a finite nonnegative number of seconds') from None
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError('requestTimeout must be a finite nonnegative number of seconds')
    return seconds or float(default)


def gateway_client_timeout(upstream=0):
    return request_timeout(upstream) + GATEWAY_RESPONSE_GRACE


def is_timeout(error):
    if isinstance(error, urllib.error.URLError):
        error = error.reason
    return isinstance(error, TimeoutError) or (isinstance(error, OSError)
        and (error.errno == errno.ETIMEDOUT or getattr(error, 'winerror', None) == 10060))


def transient_disconnect(error):
    if isinstance(error, urllib.error.URLError):
        error = error.reason
    return (is_timeout(error)
            or isinstance(error, (ConnectionError, ssl.SSLEOFError, http.client.IncompleteRead))
            or isinstance(error, socket.gaierror) and error.errno == socket.EAI_AGAIN)

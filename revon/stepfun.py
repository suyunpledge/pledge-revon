"""Step Plan's OpenAI endpoint. Never infer a subscription from a model name."""
from __future__ import annotations

from dataclasses import dataclass
import http.client
import threading
import time
from urllib.parse import urlsplit


PLAN_ID = "step-plan"
PLAN_URL = "https://api.stepfun.com/step_plan/v1"
FLASH_EFFORTS = ("low", "medium", "high")
STEP5_EFFORTS = (*FLASH_EFFORTS, "xhigh", "max")


@dataclass(frozen=True)
class PlanModel:
    context: int
    vision: bool
    efforts: tuple[str, ...] = FLASH_EFFORTS
    # Conservative default for long tool runs. The Plan directory advertises
    # 128000 for Step 5, but its public model card only documents 64K output.
    output: int = 65536
    default_output: int = 65536


# Exact /step_plan/v1/models IDs. The dated 3.5 supports medium on this route
# (directory and Chat Completions probe). No automatic alias to an undated ID.
PLAN_MODELS = {
    "step-3.7-flash": PlanModel(262144, True),
    "step-3.5-flash-2603": PlanModel(262144, False),
    "step-5": PlanModel(1024000, True, STEP5_EFFORTS, output=128000),
}


def is_plan(base_url: str) -> bool:
    try:
        url = urlsplit(str(base_url).rstrip("/"))
        return (url.scheme == "https" and url.netloc.lower() in ("api.stepfun.com", "api.stepfun.com:443")
                and url.path == "/step_plan/v1" and not url.query and not url.fragment)
    except ValueError:
        return False


def plan_model(base_url: str, model: str, wire: str = "openai") -> PlanModel | None:
    if wire == "openai" and isinstance(model, str) and model in PLAN_MODELS and is_plan(base_url):
        return PLAN_MODELS[model]
    return None


def _normalize_reasoning(message: dict) -> None:
    """Collapse the two Step aliases before redaction, replay and token accounting."""
    if not isinstance(message, dict):
        return
    alias = message.pop("reasoning", None)
    if isinstance(alias, str) and alias and not message.get("reasoning_content"):
        message["reasoning_content"] = alias


def normalize_event(event) -> None:
    choices = event.get("choices") if isinstance(event, dict) else None
    if isinstance(choices, list):
        for choice in choices:
            if isinstance(choice, dict):
                _normalize_reasoning(choice.get("delta"))
                _normalize_reasoning(choice.get("message"))


def response_filter(provider, model):
    if provider and provider.adapt and plan_model(provider.base_url, model, provider.wire):
        return normalize_event
    return None


class StreamWatch:
    """One Step response lease. A partial SSE line must not reset the progress budget."""

    def __init__(self, sock, timings, first_deadline):
        self.sock = sock
        self.timings = timings
        self.headers_at = timings.get('headers_at', time.perf_counter())
        self.deadline = first_deadline
        self.expired = False
        self._changed = threading.Condition()
        self._thread = None

    def __enter__(self):
        if self.deadline is not None and self.sock is not None:
            self._thread = threading.Thread(target=self._watch, name='step-stream-deadline', daemon=True)
            self._thread.start()
        return self

    def _watch(self):
        # socket.settimeout bounds a single recv. HTTPResponse.readline may do
        # arbitrarily many recvs for a partial HTTP chunk or an unfinished line.
        with self._changed:
            while self.deadline is not None:
                remaining = self.deadline - time.monotonic()
                if remaining <= 0:
                    self.expired = True
                    break
                self._changed.wait(remaining)
        if self.expired:
            from .http_transport import abort_socket
            abort_socket(self.sock)

    def __exit__(self, exc_type, exc, tb):
        if self._thread is not None:
            with self._changed:
                self.deadline = None
                self._changed.notify()
            # Never let a late shutdown follow this connection into the idle pool.
            self._thread.join()
        if self.expired:
            # A slow trailer may be abandoned after a complete choice. The
            # choice is still valid, but the shut-down socket must be retired.
            self.timings['expired'] = True

    def read(self, response, *, line_size=None, deadline=None):
        # A proxy error page or JSON error can also arrive with HTTP 200.
        # Keep its body on the initial deadline even though it has no SSE lines.
        if line_size is None:
            deadline = self.deadline
        if self._thread is not None:
            with self._changed:
                if deadline is not None and self.deadline is not None and deadline < self.deadline:
                    self._changed.notify()
                self.deadline = deadline
        try:
            chunk = response.read() if line_size is None else response.readline(line_size)
        except (OSError, http.client.HTTPException) as exc:
            if self.expired:
                raise TimeoutError('Step stream progress deadline expired') from exc
            raise
        if self.expired or deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError('Step stream progress deadline expired')
        if chunk and line_size is not None and 'first_line_ms' not in self.timings:
            self.timings['first_line_ms'] = round((time.perf_counter() - self.headers_at) * 1000)
        return chunk

    def note_delta(self):
        if 'first_delta_ms' not in self.timings:
            self.timings['first_delta_ms'] = round((time.perf_counter() - self.headers_at) * 1000)


def prepare_chat(payload: dict) -> None:
    """Shape a private copy, never the caller's messages or a provider fallback."""
    if "max_completion_tokens" in payload:
        limit = payload.pop("max_completion_tokens")
        if "max_tokens" in payload and payload["max_tokens"] != limit:
            raise ValueError("Step Plan 收到两个不同的输出长度，请只设置 max_tokens。")
        payload["max_tokens"] = limit
    if payload.get("stream"):
        payload["stream_options"] = {**(payload.get("stream_options") or {}), "include_usage": True}
    for message in payload.get("messages") or ():
        if isinstance(message, dict) and message.get("role") == "assistant":
            _normalize_reasoning(message)

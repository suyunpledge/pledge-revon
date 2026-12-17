"""Short-lived HTTPS connections for consecutive tool rounds on fixed model endpoints."""
from contextlib import contextmanager, ExitStack, nullcontext
from http.client import HTTPException, HTTPSConnection
from io import BufferedReader, BytesIO
import select
import socket
import ssl
from threading import Lock
from time import monotonic, perf_counter
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPSHandler, ProxyHandler, build_opener, getproxies, proxy_bypass

from .stepfun import PLAN_URL


HOST = 'ark.cn-beijing.volces.com'
CHAT_PATH = '/api/coding/v3/chat/completions'
CHAT_URL = 'https://' + HOST + CHAT_PATH
AGENT_PLAN_CHAT_URL = 'https://' + HOST + '/api/plan/v3/chat/completions'
MIMO_CHAT_URL = 'https://token-plan-cn.xiaomimimo.com/v1/chat/completions'
CONNECT_TIMEOUT = 8.0
# Retryable first attempts have a shorter TCP/TLS deadline. A fresh retry
# keeps the full budget for slower links. Neither deadline applies to a POST.
FIRST_CONNECT_TIMEOUT = 4.5
MAX_IDLE = 30.0
# Direct Coding requests return JSON. Only probe a reused socket when the
# agent can retry this same model step on a fresh connection.
REUSED_HEADER_TIMEOUT = 30.0


class SeedConnectFailed(ConnectionError):
    """TCP/TLS failed before any HTTP request bytes were sent."""


class SeedHeaderInterrupted(ConnectionError):
    """A reused connection returned no complete response headers."""


def _time_left(deadline):
    left = deadline - monotonic()
    if left <= 0:
        raise TimeoutError('Model connection deadline expired')
    return left


class _AgentPlanConnection(HTTPSConnection):
    """Use one deadline across resolved addresses, TCP and the verified TLS handshake."""

    def _dial(self, address, timeout, source_address):
        error = None
        for family, kind, proto, _, addr in socket.getaddrinfo(*address, type=socket.SOCK_STREAM):
            sock = socket.socket(family, kind, proto)
            try:
                sock.settimeout(_time_left(self.dial_deadline))
                if source_address:
                    sock.bind(source_address)
                sock.connect(addr)
                sock.settimeout(_time_left(self.dial_deadline))
                return sock
            except OSError as exc:
                error = exc
                sock.close()
                _time_left(self.dial_deadline)
        raise error or OSError('Could not resolve model endpoint')

    def connect(self):
        self._create_connection = self._dial
        super().connect()

    def getresponse(self):
        if self.first_progress_deadline is not None:
            self.sock.settimeout(min(self.timeout, _time_left(self.first_progress_deadline)))
        return super().getresponse()


class _ConnectedHTTPSHandler(HTTPSHandler):
    def __init__(self, connection):
        super().__init__(debuglevel=0)
        self.connection = connection

    def https_open(self, request):
        return self.do_open(lambda host, **kwargs: self.connection, request)


def _connect_plan(host, timeout, timings, *, label, first_limit, first_progress_deadline=None):
    """Only TCP/TLS may retry here. No headers, credentials or request body have been sent."""
    from .request_timing import transient_disconnect
    start = perf_counter()
    deadline = monotonic() + min(timeout, first_limit + CONNECT_TIMEOUT)
    if first_progress_deadline is not None:
        deadline = min(deadline, first_progress_deadline)
    for attempt in range(2):
        remaining = _time_left(deadline)
        budget = min(remaining, CONNECT_TIMEOUT if attempt else first_limit)
        conn = _AgentPlanConnection(host, timeout=budget)
        conn.set_debuglevel(0)
        conn.dial_deadline = min(deadline, monotonic() + budget)
        conn.first_progress_deadline = first_progress_deadline
        try:
            conn.connect()
            _time_left(conn.dial_deadline)
            if timings is not None:
                timings[label + '_connection'] = f'{label}_connect;dur={round((perf_counter() - start) * 1000)}'
                timings[label + '_connect_attempts'] = attempt + 1
            break
        except OSError as exc:
            conn.close()
            if timings is not None:
                timings[label + '_connection'] = f'{label}_connect_failed;dur={round((perf_counter() - start) * 1000)}'
                timings[label + '_connect_attempts'] = attempt + 1
            if (attempt or isinstance(exc, ssl.SSLCertVerificationError) or
                    not transient_disconnect(exc) or monotonic() >= deadline):
                raise URLError(exc) from exc
        except BaseException:
            conn.close()
            raise
    # A dropped socket after this point must not trigger an implicit second POST.
    conn.auto_open = False
    conn.timeout = timeout
    return conn


def open_agent_plan(request, *, timeout, first_progress_deadline=None, timings=None):
    """On a direct Ark route, retry only a failed handshake before transmitting a POST."""
    if (request.full_url != AGENT_PLAN_CHAT_URL or request.get_method() != 'POST' or
            request.host != HOST or request.has_proxy()):
        raise ValueError('Unexpected direct Seed Agent Plan request')
    from .secret_http import NoCredentialRedirect
    conn = _connect_plan(HOST, timeout, timings, label='seed', first_limit=CONNECT_TIMEOUT,
                         first_progress_deadline=first_progress_deadline)
    try:
        conn.sock.settimeout(timeout if first_progress_deadline is None else
                             min(timeout, _time_left(first_progress_deadline)))
        opener = build_opener(ProxyHandler({}), NoCredentialRedirect(), _ConnectedHTTPSHandler(conn))
        return opener.open(request, timeout=timeout)
    except HTTPError:
        raise  # Keep the standard HTTPError file object readable by the ledger and caller.
    except BaseException:
        conn.close()
        raise


class _ChatTransport:
    """One exclusively leased idle connection; each open sends precisely one POST."""

    url: str
    label: str
    connect_limit: float | None = None
    error_body_limit = 1024

    def __init__(self):
        self.lock = Lock()
        self.idle = None
        self.saved_at = 0.0
        self.closed = False
        self.idle_route = None

    def close(self):
        with self.lock:
            self.closed = True
            if self.idle:
                self.idle.close()
                self.idle = None

    def _new_connection(self, target, timeout, timings):
        return HTTPSConnection(target, timeout=timeout)

    def _take(self, timeout, scope, route, timings=None):
        with self.lock:
            connection, self.idle = self.idle, None
            expired = monotonic() - self.saved_at >= MAX_IDLE or route != self.idle_route
        if connection is not None:
            try:
                # Unconsumed TLS plaintext can be buffered by OpenSSL even if
                # the underlying descriptor is not currently readable.
                sock = connection.sock
                pending = getattr(sock, 'pending', None)
                if (not expired and sock and not (pending and pending())
                        and not select.select([sock], [], [], 0)[0]):
                    if timings is not None:
                        timings[self.label + '_connection'] = f'{self.label}_reuse;dur=0'
                        timings['connect_ms'] = 0
                    return connection
            except (OSError, ValueError):
                pass
            connection.close()
        host = urlsplit(self.url).hostname
        proxy, _account = route
        target = proxy or host
        deadline = min(timeout, self.connect_limit) if self.connect_limit else timeout
        if scope is not None:
            from .http_transport import scoped_https_connection
            conn = scoped_https_connection(scope, target, deadline)
        else:
            conn = self._new_connection(target, deadline, timings)
        if proxy:
            conn.set_tunnel(host, 443)
        return conn

    def _put(self, connection, route):
        with self.lock:
            if not self.closed and self.idle is None:
                self.idle, self.saved_at, self.idle_route = connection, monotonic(), route
                return
        connection.close()

    @contextmanager
    def open(self, request, *, timeout, timings=None, cancel_event=None, probe_reuse=False, route=('', ''),
             can_reuse=None):
        if request.full_url != self.url or request.get_method() != 'POST':
            raise ValueError('Unexpected model request destination')
        from .http_transport import cancellable_https
        lease = cancellable_https(cancel_event) if cancel_event is not None else nullcontext()
        conn = None
        reusable = False
        try:
            with lease as scope:
                connect_timeout = min(timeout, FIRST_CONNECT_TIMEOUT) if probe_reuse else timeout
                conn = self._take(connect_timeout, scope, route, timings)
                if scope is not None and conn.sock is not None:
                    scope.register(conn.sock)
                with self._exchange(conn, request, timeout, timings, probe_reuse) as response:
                    yield response
                reusable = (not response.will_close and conn.sock is not None
                            and (can_reuse is None or can_reuse()))
        except BaseException:
            reusable = False
            raise
        finally:
            if reusable and conn.sock is not None:
                self._put(conn, route)
            elif conn is not None:
                conn.close()

    @contextmanager
    def _exchange(self, conn, request, timeout, timings, probe_reuse=False):
        conn.set_debuglevel(0)  # Never inherit process-wide debugging for credentialed requests.
        fresh = conn.sock is None
        timing_key = self.label + '_connection'
        start = monotonic()
        if fresh:
            if timings is not None:
                timings[timing_key] = self.label + '_connect'
            try:
                conn.connect()  # Only TCP/TLS uses the short deadline.
            except ssl.SSLCertVerificationError:
                raise
            except OSError as exc:
                if timings is not None:
                    duration = round((monotonic() - start) * 1000)
                    timings[timing_key] = f'{self.label}_connect_failed;dur={duration}'
                    timings['connect_ms'] = duration
                if self.label == 'seed':
                    raise SeedConnectFailed(str(exc)) from exc
                raise
        if timings is not None and fresh:
            duration = round((monotonic() - start) * 1000)
            timings['connect_ms'] = duration
            timings[timing_key] = f'{self.label}_connect;dur={duration}'
        sock = conn.sock
        sock.settimeout(timeout)
        sent_at = perf_counter()
        conn.request('POST', urlsplit(self.url).path, body=request.data, headers=dict(request.header_items()))
        waiting_at = perf_counter()
        probe = probe_reuse and not fresh
        header_timeout = min(timeout, REUSED_HEADER_TIMEOUT) if probe else timeout
        if timings is not None:
            timings['send_ms'] = round((waiting_at - sent_at) * 1000)
            timings['header_timeout_s'] = header_timeout
        if probe:
            sock.settimeout(header_timeout)
        try:
            response = conn.getresponse()
        except (TimeoutError, ConnectionError, ssl.SSLEOFError) as exc:
            if timings is not None:
                timings['header_failure'] = type(exc).__name__
            if probe:
                raise SeedHeaderInterrupted(type(exc).__name__) from exc
            raise
        finally:
            if timings is not None:
                received = perf_counter()
                timings['header_wait_ms'] = round((received - waiting_at) * 1000)
                if self.label == 'step':
                    timings['headers_at'] = received
        with response:
            if probe:
                sock.settimeout(timeout)  # Keep the provider's body inactivity timeout.
            if 300 <= response.status < 400:
                raise PermissionError('Authenticated HTTP redirects are disabled')
            if not 200 <= response.status < 300:
                # The request ledger peeks at errors to distinguish billing and
                # permissions. The model/gateway must still be able to read them.
                detail = BufferedReader(BytesIO(response.read(self.error_body_limit)))
                raise HTTPError(self.url, response.status, response.reason, response.headers,
                                detail)
            yield response
            if not response.will_close and conn.sock is not None and not response.isclosed():
                # SSE ends at [DONE]; consume only the remaining blank line and HTTP trailer.
                # An interrupted stream or a slow/incomplete trailer retires the connection.
                try:
                    conn.sock.settimeout(min(.2, timeout))
                    if response.read(8).strip() or not response.isclosed():
                        conn.close()
                except (OSError, HTTPException):
                    conn.close()


class SeedTransport(_ChatTransport):
    url = CHAT_URL
    label = 'seed'
    connect_limit = CONNECT_TIMEOUT

    def __init__(self):
        super().__init__()
        self.connect_failures = 0

    @contextmanager
    def open_coding(self, request, *, timeout, cancel_event=None, timings, probe_reuse=False):
        # The outer step owns the retry. If two direct handshakes fail, retain
        # the system proxy route used by older desktop installations. Never
        # switch paths after a POST may have reached Ark.
        from .http_transport import open_response
        with ExitStack() as stack:
            try:
                response = stack.enter_context(self.open(request, timeout=timeout, timings=timings,
                                                         cancel_event=cancel_event, probe_reuse=probe_reuse))
            except SeedConnectFailed:
                self.connect_failures += 1
                if self.connect_failures < 2 or not getproxies().get('https') or proxy_bypass(HOST):
                    raise
                timings['seed_connection'] = 'system_proxy_after_connect'
                response = stack.enter_context(open_response(request, timeout=timeout, cancel_event=cancel_event))
            else:
                self.connect_failures = 0
            yield response


class StepPlanTransport(_ChatTransport):
    """One short-lived, direct connection for the gateway's Step Plan tool loop."""
    url = PLAN_URL + '/chat/completions'
    label = 'step'
    error_body_limit = 2 * 1024 * 1024

    @staticmethod
    def server_timing(timings):
        # Only locally measured durations. Never forward upstream diagnostic headers.
        fields = [timings['step_connection'], f"step_send;dur={timings['send_ms']}",
                  f"step_headers;dur={timings['header_wait_ms']}"]
        if timings.get('step_connect_attempts', 0) > 1:
            fields.append('step_redial')
        return ', '.join(fields)

    def _new_connection(self, target, timeout, timings):
        if target != urlsplit(self.url).hostname:
            raise ValueError('Unexpected Step Plan host')
        return _connect_plan(target, timeout, timings, label=self.label, first_limit=FIRST_CONNECT_TIMEOUT)


class MimoTransport(_ChatTransport):
    url = MIMO_CHAT_URL
    label = 'mimo'
    error_body_limit = 2 * 1024 * 1024

    @classmethod
    def route(cls, account, proxy=None):
        """Return a pool key or None to use urllib's existing proxy handling."""
        host = urlsplit(cls.url).hostname
        proxy = getproxies().get('https') if proxy is None else proxy
        if not proxy or proxy_bypass(host):
            return '', account
        try:
            addr = urlsplit(proxy if '://' in proxy else 'http://' + proxy)
            if (addr.scheme == 'http' and addr.hostname and not addr.username
                    and not addr.password and addr.path in ('', '/') and not addr.query and not addr.fragment):
                port = addr.port or 80
                host = f'[{addr.hostname}]' if ':' in addr.hostname else addr.hostname
                return f'{host}:{port}', account
        except ValueError:
            pass
        return None

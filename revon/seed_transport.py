"""Short-lived HTTPS connections for consecutive tool rounds on fixed model endpoints."""
from contextlib import contextmanager, ExitStack, nullcontext
from http.client import HTTPException, HTTPSConnection
from io import BufferedReader, BytesIO
import select
import ssl
from threading import Lock
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import getproxies, proxy_bypass


HOST = 'ark.cn-beijing.volces.com'
CHAT_PATH = '/api/coding/v3/chat/completions'
CHAT_URL = 'https://' + HOST + CHAT_PATH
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

    def _take(self, timeout, scope, route):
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
            conn = HTTPSConnection(target, timeout=deadline)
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
    def open(self, request, *, timeout, timings=None, cancel_event=None, probe_reuse=False, route=('', '')):
        if request.full_url != self.url or request.get_method() != 'POST':
            raise ValueError('Unexpected model request destination')
        from .http_transport import cancellable_https
        lease = cancellable_https(cancel_event) if cancel_event is not None else nullcontext()
        conn = None
        reusable = False
        try:
            with lease as scope:
                connect_timeout = min(timeout, FIRST_CONNECT_TIMEOUT) if probe_reuse else timeout
                conn = self._take(connect_timeout, scope, route)
                if scope is not None and conn.sock is not None:
                    scope.register(conn.sock)
                with self._exchange(conn, request, timeout, timings, probe_reuse) as response:
                    yield response
                reusable = not response.will_close and conn.sock is not None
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
        if timings is not None:
            duration = round((monotonic() - start) * 1000)
            timings['connect_ms'] = duration if fresh else 0
            timings[timing_key] = f'{self.label}_connect;dur={duration}' if fresh else f'{self.label}_reuse;dur=0'
        sock = conn.sock
        sock.settimeout(timeout)
        sent_at = monotonic()
        conn.request('POST', urlsplit(self.url).path, body=request.data, headers=dict(request.header_items()))
        waiting_at = monotonic()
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
                timings['header_wait_ms'] = round((monotonic() - waiting_at) * 1000)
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

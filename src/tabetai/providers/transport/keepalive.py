"""Let ``urllib.request.urlopen`` reuse HTTPS connections in this process.

urllib closes the connection after every answer, so each page of a restaurant paid for a new
handshake. Pacing, refusals and caching stay with the callers. Only GET, and a POST that its caller
marks with ``read_only``, reuse a connection: a request that changes something must never be sent twice. Proxies keep urllib's own handling.
"""

import atexit
import io
import select
import socket
import ssl
import threading
import urllib.request
from collections import defaultdict, deque
from concurrent.futures import Future
from functools import lru_cache
from http.client import HTTPSConnection
from urllib.error import URLError
from urllib.response import addinfourl

from tabetai.providers.markets import route
from tabetai.providers.profiles import PROFILES
from tabetai.providers.transport.cooldown import Cooldown

MOST_BYTES = 32 * 1024 * 1024  # callers set their own, lower limits
HANDSHAKE_S = 3.0  # how long a request waits for a connection that is already being opened


@lru_cache(maxsize=1)
def _context():
    return ssl.create_default_context()


def hung_up(conn):
    """True when the server closed an idle connection. Nothing else makes one readable between requests."""
    try:
        return bool(conn.sock and select.select([conn.sock], [], [], 0)[0])
    except (OSError, TypeError, ValueError):  # closed here, or a stand-in without a real socket
        return False


class Pool:
    """Idle connections by host. One still being opened counts, so its request does not open another."""

    def __init__(self, connect=HTTPSConnection):
        self._connect, self._idle, self._lock = connect, defaultdict(deque), threading.Lock()

    def new(self, host, timeout):
        return self._connect(host, timeout=timeout, context=_context())

    def take(self, host):
        while True:
            with self._lock:
                waiting = self._idle[host].popleft() if self._idle[host] else None
            try:
                connection = waiting.result(HANDSHAKE_S) if waiting else None
            except (OSError, TimeoutError):
                return None  # the request opens its own and reports the error
            if connection is None or not hung_up(connection):
                return connection
            connection.close()

    def give(self, host, connection):
        ready = Future()
        ready.set_result(connection)
        with self._lock:
            self._idle[host].append(ready)

    def warm(self, host):
        """Have one connection open, starting in the background. This sends no request."""
        ready = self.take(host)
        if ready:
            self.give(host, ready)
            return
        if urllib.request.getproxies().get("https") and not urllib.request.proxy_bypass(host):
            return
        ready = Future()
        with self._lock:
            self._idle[host].append(ready)

        def connect():
            try:
                connection = self.new(host, HANDSHAKE_S)
                connection.connect()
                ready.set_result(connection)
            except Exception as error:
                ready.set_exception(error)

        threading.Thread(target=connect, daemon=True).start()

    def close(self):
        with self._lock:
            idle = [ready for waiting in self._idle.values() for ready in waiting]
            self._idle.clear()
        for ready in idle:
            if ready.done() and not ready.exception():
                ready.result().close()


def read_only(request):
    """Mark a POST that only asks a question, so it may reuse a connection and be sent again if that one had closed."""
    request.read_only = True
    return request


class _Handler(urllib.request.HTTPSHandler):
    def __init__(self, pool):
        super().__init__()
        self._pool = pool

    def https_open(self, request):
        reads = request.get_method() == "GET" or getattr(request, "read_only", False)
        if not reads or request._tunnel_host:
            return super().https_open(request)
        host = request.host
        connection = self._pool.take(host)
        if connection:
            try:
                return self._send(connection, request)
            except ConnectionError:
                pass  # the server may close an idle connection at any time
        try:
            return self._send(self._pool.new(host, request.timeout), request)
        except TimeoutError:
            raise
        except OSError as error:
            raise URLError(error) from error

    def _send(self, connection, request):
        try:
            if connection.sock:
                connection.sock.settimeout(request.timeout)
            connection.request(request.get_method(), request.selector, body=request.data,
                               headers={**request.unredirected_hdrs, **request.headers})
            reply = connection.getresponse()
            body = reply.read(MOST_BYTES)
        except BaseException:
            connection.close()
            raise
        if reply.will_close or not reply.isclosed():
            connection.close()
        else:
            self._pool.give(request.host, connection)
        answer = addinfourl(io.BytesIO(body), reply.headers, request.full_url, reply.status)
        answer.msg = reply.reason
        return answer


_pool = Pool()
atexit.register(_pool.close)


def _warm_dns(host):
    """Resolve DNS in the background for hosts served outside urllib (zero socket opened)."""
    def resolve():
        try:
            socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        except OSError:
            pass
    threading.Thread(target=resolve, daemon=True).start()


def warm_host(provider, host, pool=_pool):
    """Open one connection in the background for a request that is sure to follow, unless the site asked us to stop."""
    pause = Cooldown(provider)
    if not pause.remaining() and not pause.refused():
        pool.warm(host)


def warm_provider(name, pool=_pool):
    """Open connections (or warm DNS) for one named provider, unless it asked us to stop."""
    profile = next((p for p in PROFILES if p.name == name), None)
    if not profile:
        return
    pause = Cooldown(profile.name)
    if pause.remaining() or pause.refused():
        return
    if profile.connects:
        for host in profile.connects:
            pool.warm(host)
    elif profile.name != "tabelog":
        for host in sorted(profile.hosts)[:1]:
            _warm_dns(host)


def warm_sellers(primary, pool=_pool, *, market="JP"):
    """Open the connections that the lists beside `primary` use, except to a provider that asked us to stop."""
    allowed = route(market, "discover").direct
    for profile in PROFILES:
        # Speculative warmup has no validated city or locale. Defer restricted adapters.
        if profile.requires_area or profile.discovery_cities or profile.discovery_locales:
            continue
        if profile.name in allowed and profile.joins and profile.name != primary:
            pause = Cooldown(profile.name)
            if not pause.remaining() and not pause.refused():
                if profile.connects:
                    for host in profile.connects:
                        pool.warm(host)
                else:
                    for host in sorted(profile.hosts)[:1]:
                        _warm_dns(host)


@lru_cache(maxsize=1)
def install():
    """Make later `urlopen` calls reuse connections. Repeating it changes nothing."""
    urllib.request.install_opener(urllib.request.build_opener(_Handler(_pool)))

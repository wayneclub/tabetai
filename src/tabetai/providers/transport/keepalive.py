"""Let ``urllib.request.urlopen`` reuse HTTPS connections in this process.

urllib closes the connection after every answer, so each page of a restaurant paid for a new
handshake. Pacing, refusals and caching stay with the callers. Only GET, and a POST that its caller
marks with ``read_only``, reuse a connection: a request that changes something must never be sent twice. Proxies keep urllib's own handling.
"""

import atexit
import io
import socket
import threading
import urllib.request
from functools import lru_cache
from http.client import HTTPSConnection
from urllib.error import URLError
from urllib.response import addinfourl

from tabetai.providers.markets import route
from tabetai.providers.profiles import PROFILES
from tabetai.providers.transport import connections
from tabetai.providers.transport.cooldown import Cooldown

MOST_BYTES = 32 * 1024 * 1024  # callers set their own, lower limits
HANDSHAKE_S = 3.0  # how long a background handshake may take


class Pool(connections.Pool):
    """Connections by host, for requests that use no proxy."""

    def __init__(self, connect=HTTPSConnection):
        super().__init__()
        self._connect = connect

    def new(self, host, timeout):
        return self._connect(host, timeout=timeout, context=connections.context())

    def warm(self, host):
        """Have one connection open, starting in the background. This sends no request."""
        ready = self.take(host)
        if ready:
            self.give(host, ready)
            return
        if urllib.request.getproxies().get("https") and not urllib.request.proxy_bypass(host):
            return

        def connect():
            connection = self.new(host, HANDSHAKE_S)
            connection.connect()
            return connection

        self.open_soon(host, connect)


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


def _may_ask(provider):
    pause = Cooldown(provider)
    return not pause.remaining() and not pause.refused()


def _warm(profile, pool):
    for host in profile.connects:
        pool.warm(host)
    if not profile.connects:
        for host in sorted(profile.hosts)[:1]:
            _warm_dns(host)


def warm_host(provider, host, pool=_pool):
    """Open one connection in the background for a request that is sure to follow, unless the site asked us to stop."""
    if _may_ask(provider):
        pool.warm(host)


def warm_provider(name, pool=_pool):
    """Open connections (or warm DNS) for one named provider, unless it asked us to stop."""
    profile = next((p for p in PROFILES if p.name == name), None)
    if profile and _may_ask(name) and (profile.connects or name != "tabelog"):
        _warm(profile, pool)


def warm_sellers(primary, pool=_pool, *, market="JP"):
    """Open the connections that the lists beside `primary` use, except to a provider that asked us to stop."""
    allowed = route(market, "discover").direct
    for profile in PROFILES:
        # Speculative warmup has no validated city or locale. Defer restricted adapters.
        if profile.requires_area or profile.discovery_cities or profile.discovery_locales:
            continue
        if profile.name in allowed and profile.joins and profile.name != primary and _may_ask(profile.name):
            _warm(profile, pool)


def opener(*handlers):
    """An opener with its own rules, such as following no redirect, over the shared connections."""
    return urllib.request.build_opener(_Handler(_pool), *handlers)


@lru_cache(maxsize=1)
def install():
    """Make later `urlopen` calls reuse connections. Repeating it changes nothing."""
    urllib.request.install_opener(opener())

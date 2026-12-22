"""Shared, concurrent, cached read-only transport for public Tabelog pages.

One process-wide client (``client``) is reused by every caller; never create
a new HTTP client per request/restaurant.  Requests run concurrently with a
bounded in-flight limit and a shared start-rate gate, connections are pooled
per host (keep-alive), identical in-flight requests are de-duplicated
(singleflight), and successful public pages are cached in memory and on
disk with a TTL that depends on how volatile the page is:

- availability / vacancy-filtered search: 90 seconds
- plain search lists: 5 minutes
- restaurant detail / courses / menu / reviews / photos: 12 hours

Only public, unauthenticated GET pages are cached.  Errors and
401/403/429 responses are never cached, and a 401/403/429 stops further
lookups for the rest of the process (hard stop, no retry storm).
Set ``TABETAI_NO_CACHE=1`` to bypass the cache, ``TABETAI_CACHE_DIR`` to
move the disk cache, ``TABETAI_HTTP_CONCURRENCY`` / ``TABETAI_HTTP_INTERVAL``
to tune pacing.
"""
import atexit
import gzip
import hashlib
import os
import queue
import ssl
import threading
import time
from http.client import HTTPSConnection, HTTPException, RemoteDisconnected
from urllib.error import HTTPError
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.request import (HTTPRedirectHandler, Request, build_opener,
                            getproxies, proxy_bypass)

HOSTS = {"tabelog.com", "s.tabelog.com"}
REDIRECTS = {301, 302, 303, 307, 308}
MAX_BYTES = 8 * 1024 * 1024


def _validate(url):
    parts = urlsplit(url)
    if (parts.scheme != "https" or parts.hostname not in HOSTS
            or parts.port not in (None, 443) or parts.username is not None
            or parts.password is not None):
        raise ValueError("Only official HTTPS Tabelog URLs are supported.")
    return parts


def _ttl_for(url):
    if "svd=" in url or "vac_net" in url:
        return 90.0            # availability: volatile
    if "/rstLst" in url:
        return 300.0           # search list
    return 12 * 3600.0         # detail/courses/menu/reviews/photos


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class PublicHTTP:
    """One shared client: pooled connections + bounded concurrency + cache."""

    def __init__(self, *, interval=None, timeout=25, factory=HTTPSConnection,
                 proxy_for=None, clock=time.monotonic, sleep=time.sleep,
                 concurrency=None, cache_dir=None, use_cache=None):
        try:
            self._interval = float(os.environ.get("TABETAI_HTTP_INTERVAL", 0.08)
                                   if interval is None else interval)
        except (TypeError, ValueError):
            self._interval = 0.08
        self._timeout = timeout
        self._clock = clock
        self._sleep = sleep
        self._factory = factory
        self._proxy_for = proxy_for or self._env_proxy
        try:
            concurrency = int(os.environ.get("TABETAI_HTTP_CONCURRENCY", 12)
                              if concurrency is None else concurrency)
        except (TypeError, ValueError):
            concurrency = 12
        self._sem = threading.BoundedSemaphore(max(1, concurrency))
        self._pace_lock = threading.Lock()
        self._next_start = 0.0
        self._pools = {}                       # key -> queue.Queue of conns
        self._pools_lock = threading.Lock()
        self._blocked = None
        self._blocked_lock = threading.Lock()
        self._opener = None
        self._context = None
        self._context_lock = threading.Lock()
        # cache: key -> (expires_at_wall, text); in-flight: key -> Event+box
        self._use_cache = (os.environ.get("TABETAI_NO_CACHE") != "1"
                           if use_cache is None else use_cache)
        self._cache_dir = (cache_dir or os.environ.get("TABETAI_CACHE_DIR")
                           or os.path.expanduser("~/.cache/tabetai/http"))
        self._mem = {}
        self._inflight = {}
        self._cache_lock = threading.Lock()
        self.stats = {"network": 0, "mem_hits": 0, "disk_hits": 0, "deduped": 0}
        self._stats_lock = threading.Lock()

    @staticmethod
    def _env_proxy(host):
        return None if proxy_bypass(host) else getproxies().get("https")

    def _bump(self, name):
        with self._stats_lock:
            self.stats[name] += 1

    # ---- pacing: reserve a start slot, then sleep outside the lock ----
    def _pace(self, url=""):
        # The official vacancy JSON API returns a few hundred bytes; a
        # shorter gate for it keeps 7-day probes from dominating the run.
        interval = min(self._interval, 0.03) if "/booking/calendar/" in url else self._interval
        with self._pace_lock:
            now = self._clock()
            start = max(now, self._next_start)
            self._next_start = start + interval
        wait = start - self._clock()
        if wait > 0:
            self._sleep(wait)

    # ---- connection pool (shared, keep-alive, per host+proxy) ----
    def _pool(self, key):
        with self._pools_lock:
            return self._pools.setdefault(key, queue.Queue())

    def _checkout(self, key, host, via):
        try:
            return self._pool(key).get_nowait()
        except queue.Empty:
            pass
        with self._context_lock:
            if self._context is None:
                self._context = ssl.create_default_context()
            context = self._context
        conn = self._factory(via.hostname if via else host,
                             (via.port or 80) if via else 443,
                             timeout=self._timeout, context=context)
        if via:
            conn.set_tunnel(host, 443)
        return conn

    def _checkin(self, key, conn, reusable):
        if reusable:
            self._pool(key).put(conn)
        else:
            try:
                conn.close()
            except Exception:
                pass

    def close(self):
        with self._pools_lock:
            pools = list(self._pools.values())
            self._pools.clear()
        for pool in pools:
            while True:
                try:
                    pool.get_nowait().close()
                except Exception:
                    break

    def _get(self, url, parts, headers):
        host = parts.hostname
        proxy = self._proxy_for(host)
        via = urlsplit(proxy if "://" in proxy else f"http://{proxy}") if proxy else None
        if via and (via.scheme != "http" or not via.hostname or via.username is not None):
            if self._opener is None:
                self._opener = build_opener(_NoRedirect())
            self._pace(url)
            try:
                with self._opener.open(Request(url, headers=headers), timeout=self._timeout) as res:
                    return res.status, res.headers, res.read(MAX_BYTES + 1)
            except HTTPError as exc:
                try:
                    return exc.code, exc.headers, b""
                finally:
                    exc.close()

        key = (host, proxy)
        path = urlunsplit(("", "", parts.path or "/", parts.query, ""))
        for attempt in range(2):
            conn = self._checkout(key, host, via)
            was_open = conn.sock is not None
            self._pace(url)
            try:
                conn.request("GET", path, headers=headers)
                response = conn.getresponse()
            except RemoteDisconnected:
                self._checkin(key, conn, False)
                if was_open and attempt == 0:
                    continue
                raise
            except (OSError, HTTPException):
                self._checkin(key, conn, False)
                raise
            try:
                body = response.read(MAX_BYTES + 1) if response.status == 200 else b""
                reusable = not response.will_close and response.status == 200 \
                    and len(body) <= MAX_BYTES
                return response.status, response.headers, body, key, conn, reusable
            except (OSError, HTTPException):
                self._checkin(key, conn, False)
                raise
            finally:
                response.close()

    def _fetch_network(self, url, headers):
        for _ in range(4):
            parts = _validate(url)
            with self._blocked_lock:
                blocked = self._blocked
            if blocked is not None:
                raise HTTPError(url, blocked, "Provider denied further lookups", None, None)
            with self._sem:
                self._bump("network")
                try:
                    result = self._get(url, parts, headers)
                except HTTPException as exc:
                    raise OSError("Tabelog response could not be read") from exc
            if len(result) == 3:  # proxy-opener path, no pooled conn
                status, response_headers, body = result
            else:
                status, response_headers, body, key, conn, reusable = result
                self._checkin(key, conn, reusable)
            if status == 200:
                if len(body) > MAX_BYTES:
                    raise OSError("Tabelog response exceeded the read limit")
                if "gzip" in (response_headers.get("Content-Encoding") or ""):
                    body = gzip.decompress(body)
                return body.decode("utf-8", "ignore")
            if status in (401, 403, 429):
                with self._blocked_lock:
                    self._blocked = status
            if status in REDIRECTS and response_headers.get("Location"):
                url = urljoin(url, response_headers["Location"])
                continue
            raise HTTPError(url, status, "Tabelog request failed", response_headers, None)
        raise OSError("Too many Tabelog redirects")

    # ---- cache (memory + disk, TTL by page volatility) ----
    def _cache_key(self, url, headers):
        lang = (headers or {}).get("Accept-Language", "")
        return hashlib.sha256(f"{lang}\n{url}".encode()).hexdigest()

    def _cache_get(self, key):
        now = time.time()
        with self._cache_lock:
            hit = self._mem.get(key)
            if hit and hit[0] > now:
                self._bump("mem_hits")
                return hit[1]
        try:
            path = os.path.join(self._cache_dir, key)
            with open(path, "rb") as f:
                head, _, body = f.read().partition(b"\n")
            if float(head) > now:
                text = body.decode("utf-8", "ignore")
                with self._cache_lock:
                    self._mem[key] = (float(head), text)
                self._bump("disk_hits")
                return text
        except Exception:
            pass
        return None

    def _cache_put(self, key, url, text):
        expires = time.time() + _ttl_for(url)
        with self._cache_lock:
            self._mem[key] = (expires, text)
        try:
            os.makedirs(self._cache_dir, exist_ok=True)
            tmp = os.path.join(self._cache_dir, f".{key}.{threading.get_ident()}.tmp")
            with open(tmp, "wb") as f:
                f.write(f"{expires}\n".encode())
                f.write(text.encode("utf-8", "ignore"))
            os.replace(tmp, os.path.join(self._cache_dir, key))
        except Exception:
            pass

    def fetch(self, url, headers):
        _validate(url)
        headers = {"Accept-Encoding": "gzip", **(headers or {})}
        if not self._use_cache:
            return self._fetch_network(url, headers)
        key = self._cache_key(url, headers)
        hit = self._cache_get(key)
        if hit is not None:
            return hit
        # singleflight: identical concurrent requests share one network call
        with self._cache_lock:
            box = self._inflight.get(key)
            if box is None:
                box = {"event": threading.Event(), "text": None, "error": None}
                self._inflight[key] = box
                owner = True
            else:
                owner = False
        if not owner:
            self._bump("deduped")
            box["event"].wait()
            if box["error"] is not None:
                raise box["error"]
            return box["text"]
        try:
            text = self._fetch_network(url, headers)
            self._cache_put(key, url, text)
            box["text"] = text
            return text
        except BaseException as exc:
            box["error"] = exc
            raise
        finally:
            with self._cache_lock:
                self._inflight.pop(key, None)
            box["event"].set()


# The one shared client for the whole process. Import and reuse this;
# never instantiate PublicHTTP per request or per restaurant.
client = PublicHTTP()
atexit.register(client.close)

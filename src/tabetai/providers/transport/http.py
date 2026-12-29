"""Shared, concurrent, cached read-only transport for public Tabelog pages.

One process-wide client (``client``) is reused by every caller; never create
a new HTTP client per request/restaurant.  Requests run concurrently with a
bounded in-flight limit and a shared start-rate gate, connections are pooled
per host (keep-alive), identical in-flight requests are de-duplicated
(singleflight), and successful public pages are cached in memory and on
disk with a TTL that depends on how volatile the page is:

- availability / vacancy-filtered search: 90 seconds
- plain search lists: 1 hour (rating order, no seats)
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
import io
import os
import queue
import re
import ssl
import threading
import time

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
from http.client import HTTPSConnection, HTTPException, RemoteDisconnected
from urllib.error import HTTPError
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.request import (HTTPRedirectHandler, Request, build_opener,
                            getproxies, proxy_bypass)

from tabetai.providers.transport.errors import status_error
from tabetai.providers.transport.cooldown import Cooldown, cache_dir as cache_dir_default
from tabetai.providers.transport.keepalive import hung_up
from tabetai.providers.transport.turnstile import Turnstile, Unneeded

HOSTS = {"tabelog.com", "s.tabelog.com"}
REDIRECTS = {301, 302, 303, 307, 308}
MAX_BYTES = 8 * 1024 * 1024


def _validate(url, hosts=None):
    parts = urlsplit(url)
    if (parts.scheme != "https" or parts.hostname not in (HOSTS if hosts is None else hosts)
            or parts.port not in (None, 443) or parts.username is not None
            or parts.password is not None):
        raise ValueError("Only configured HTTPS provider hosts are supported.")
    return parts


_DETAIL_PATH = re.compile(r"/\d{6,}/|/(?:party|dtlmenu|dtlrvwlst|dtlphotolst|booking)(?:/|$)")


def _ttl_for(url):
    if "svd=" in url or "vac_net" in url:
        return 90.0            # availability: volatile
    if "/rstLst" in url:
        return 3600.0          # search list (legacy /rstLst/ path)
    if "/dtlrvwlst/" in url:
        return 72 * 3600.0     # reviews are weighed by month of visit
    path = urlsplit(url).path
    if path.startswith(("/tw/", "/en/", "/kr/", "/cn/", "/th/")) and not _DETAIL_PATH.search(path):
        return 3600.0          # canonical area search list (e.g. /tw/tokyo/A1301/A130101/)
    return 12 * 3600.0         # detail/courses/menu/reviews/photos


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class PublicHTTP:
    """One shared client: pooled connections + bounded concurrency + cache."""

    def __init__(self, *, interval=None, timeout=25, factory=HTTPSConnection,
                 proxy_for=None, clock=time.monotonic, sleep=time.sleep,
                 concurrency=None, cache_dir=None, use_cache=None,
                 allowed_hosts=None, binary=False, max_bytes=MAX_BYTES,
                 retry_timeouts=False, cooldown=None):
        self._hosts = HOSTS if allowed_hosts is None else frozenset(allowed_hosts)
        self._binary = binary
        self._max_bytes = max_bytes
        try:
            self._interval = float(os.environ.get("TABETAI_HTTP_INTERVAL", 0.08)
                                   if interval is None else interval)
        except (TypeError, ValueError):
            self._interval = 0.08
        self._timeout = timeout
        self._retry_timeouts = retry_timeouts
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
        self._turns = Turnstile()
        self._last = set()  # addresses whose pages can wait for all others
        self._pools = {}                       # key -> queue.Queue of conns
        self._pools_lock = threading.Lock()
        self._blocked = None
        self._cooldown = cooldown
        self._blocked_lock = threading.Lock()
        self._opener = None
        self._context = None
        self._context_lock = threading.Lock()
        # cache: key -> (expires_at_wall, text); in-flight: key -> Event+box
        self._use_cache = (os.environ.get("TABETAI_NO_CACHE") != "1"
                           if use_cache is None else use_cache)
        if binary:
            self._use_cache = False  # text cache format is intentionally not used for media
        self._cache_dir = cache_dir or cache_dir_default()
        self._mem = {}
        self._inflight = {}
        self._cache_lock = threading.Lock()
        self.stats = {"network": 0, "mem_hits": 0, "disk_hits": 0, "deduped": 0,
                      "wire_bytes": 0, "decoded_bytes": 0, "gzip_responses": 0}
        self._stats_lock = threading.Lock()

    def resume(self):
        """Forget a refusal between commands, as a new process would. A pause on disk still counts."""
        with self._blocked_lock:
            self._blocked = None

    @staticmethod
    def _env_proxy(host):
        return None if proxy_bypass(host) else getproxies().get("https")

    def _bump(self, name, amount=1):
        with self._stats_lock:
            self.stats[name] += amount

    def assisted_pacing(self):
        """Use a shorter interval only for the dedicated assisted CLI process.

        A stalled socket gets one paced retry instead of holding every card.
        """
        self._timeout, self._retry_timeouts = min(self._timeout, 5), True
        if "TABETAI_HTTP_INTERVAL" not in os.environ:
            with self._pace_lock:
                self._interval = 0.1

    @property
    def blocked_status(self):
        with self._blocked_lock:
            return self._blocked

    def _check_allowed(self, url):
        status = self.blocked_status
        if status is not None:
            raise status_error(url, status, "Provider denied further lookups", None)
        if self._cooldown and self._cooldown.remaining():
            raise status_error(url, 429, "Waiting after a recent request limit", None)

    # ---- pacing: in turn, reserve a start slot and sleep until it ----
    def _pace_file(self, host):
        safe = "".join(c if c.isalnum() or c in ".-" else "_" for c in (host or "default").lower())
        return os.path.join(self._cache_dir, f"pace-{safe}.json")

    def _pace_lock_file(self, host):
        safe = "".join(c if c.isalnum() or c in ".-" else "_" for c in (host or "default").lower())
        return os.path.join(self._cache_dir, f"pace-{safe}.lock")

    def forget(self, urls):
        """Skip the queued requests for these pages. One already sent goes on."""
        self._turns.forget(urls)

    def put_off(self, urls):
        """Let the pages under these addresses go last. Only a finished card needs them."""
        self._last.update(urls)

    def _rank(self, url):
        """Restaurant pages settle a choice, and reviews only add to it."""
        return 2 if url.startswith(tuple(self._last)) else 1 if "/dtlrvwlst/" in url else 0

    def _pace(self, url=""):
        with self._turns.turn(url, rank=self._rank(url)):
            if self._blocked is None:
                self._take_slot(url)

    def _take_slot(self, url):
        # The official vacancy JSON API returns a few hundred bytes; a
        # shorter gate for it keeps 7-day probes from dominating the run.
        interval = min(self._interval, 0.03) if "/booking/calendar/" in url else self._interval
        persist = interval > 0 and self._clock is time.monotonic
        host = urlsplit(url).hostname if (persist and url) else ""
        lock = None
        start = self._clock()
        try:
            if persist and host:
                os.makedirs(self._cache_dir, exist_ok=True)
                lock = open(self._pace_lock_file(host), "a+")
                if fcntl is not None:
                    fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            with self._pace_lock:
                now = self._clock()
                now_wall = time.time() if persist else 0.0
                next_t = self._next_start
                if persist and host:
                    try:
                        with open(self._pace_file(host), encoding="utf-8") as f:
                            disk_next = float(f.read().strip())
                        if now_wall < disk_next <= now_wall + max(5.0, interval * 4):
                            next_t = max(next_t, now + (disk_next - now_wall))
                    except (OSError, ValueError):
                        pass
                start = max(now, next_t)
                self._next_start = start + interval
                if persist and host:
                    try:
                        path = self._pace_file(host)
                        os.makedirs(os.path.dirname(path), exist_ok=True)
                        tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
                        with open(tmp, "w", encoding="utf-8") as f:
                            f.write(f"{now_wall + (self._next_start - now):.6f}")
                        os.replace(tmp, path)
                    except OSError:
                        pass
        finally:
            if lock is not None:
                if fcntl is not None:
                    fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
                lock.close()
        wait = start - self._clock()
        if wait > 0:
            self._sleep(wait)

    # ---- connection pool (shared, keep-alive, per host+proxy) ----
    def _pool(self, key):
        with self._pools_lock:
            return self._pools.setdefault(key, queue.Queue())

    def _checkout(self, key, host, via):
        while True:
            try:
                conn = self._pool(key).get_nowait()
            except queue.Empty:
                break
            if not hung_up(conn):
                return conn
            conn.close()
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

    def warm(self, host, count):
        """Open pooled connections in the background. This sends no request."""
        def connect():
            try:
                proxy = self._proxy_for(host)
                if proxy or host not in self._hosts:
                    return
                conn = self._checkout((host, proxy), host, None)
                if conn.sock is None:
                    conn.connect()
                self._checkin((host, proxy), conn, True)
            except (OSError, HTTPException):
                pass  # the real read opens its own connection and reports errors
        for _ in range(count):
            threading.Thread(target=connect, daemon=True).start()

    def _can_retry(self, exc, attempt):
        return self._retry_timeouts and attempt == 0 and isinstance(exc, TimeoutError)

    def _get(self, url, parts, headers):
        host = parts.hostname
        proxy = self._proxy_for(host)
        via = urlsplit(proxy if "://" in proxy else f"http://{proxy}") if proxy else None
        if via and (via.scheme != "http" or not via.hostname or via.username is not None):
            if self._opener is None:
                self._opener = build_opener(_NoRedirect())
            self._pace(url)
            self._check_allowed(url)
            try:
                with self._opener.open(Request(url, headers=headers), timeout=self._timeout) as res:
                    return res.status, res.headers, res.read(self._max_bytes + 1)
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
            try:
                if not was_open and self._blocked is None:
                    # Handshake while the gate holds this request, not after it.
                    conn.connect()
                self._pace(url)
                self._check_allowed(url)
                conn.request("GET", path, headers=headers)
                response = conn.getresponse()
            except Unneeded:
                self._checkin(key, conn, conn.sock is not None)
                raise
            except RemoteDisconnected:
                self._checkin(key, conn, False)
                if was_open and attempt == 0:
                    continue
                raise
            except (OSError, HTTPException) as exc:
                self._checkin(key, conn, False)
                if self._can_retry(exc, attempt):
                    continue
                raise
            try:
                if response.status == 200:
                    body = response.read(self._max_bytes + 1)
                    reusable = not response.will_close and len(body) <= self._max_bytes
                elif response.status in REDIRECTS:
                    # Drain short redirect bodies so pooled TLS connections stay reusable.
                    body = b""
                    drained = response.read(65537)
                    reusable = not response.will_close and len(drained) <= 65536
                else:
                    body = b""
                    reusable = False
                return response.status, response.headers, body, key, conn, reusable
            except (OSError, HTTPException) as exc:
                self._checkin(key, conn, False)
                if self._can_retry(exc, attempt):
                    continue
                raise
            finally:
                response.close()

    def _fetch_network(self, url, headers):
        for _ in range(4):
            parts = _validate(url, self._hosts)
            self._check_allowed(url)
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
                self._bump("wire_bytes", len(body))
                if len(body) > self._max_bytes:
                    raise OSError("Tabelog response exceeded the read limit")
                if not self._binary and response_headers.get("Content-Encoding", "").lower() == "gzip":
                    try:
                        with gzip.GzipFile(fileobj=io.BytesIO(body)) as stream:
                            body = stream.read(self._max_bytes + 1)
                    except (OSError, EOFError) as exc:
                        raise OSError("Invalid compressed Tabelog response") from exc
                    if len(body) > self._max_bytes:
                        raise OSError("Decoded Tabelog response exceeded the read limit")
                    self._bump("gzip_responses")
                self._bump("decoded_bytes", len(body))
                return body if self._binary else body.decode("utf-8", "ignore")
            if status in (401, 403, 429):
                with self._blocked_lock:
                    first, self._blocked = self._blocked is None, status
                if first and status == 429 and self._cooldown:
                    self._cooldown.start(response_headers.get("Retry-After"))
            if status in REDIRECTS and response_headers.get("Location"):
                url = urljoin(url, response_headers["Location"])
                continue
            raise status_error(url, status, "Tabelog request failed", response_headers)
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
        _validate(url, self._hosts)
        self._turns.want(url)
        headers = dict(headers or {})
        if not self._binary:
            headers.setdefault("Accept-Encoding", "gzip")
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
client = PublicHTTP(cooldown=Cooldown())
atexit.register(client.close)

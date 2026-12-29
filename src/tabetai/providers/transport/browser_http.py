"""Shared pacing, cache and stop rules for public web pages, over plain HTTP or a browser.

Hot Pepper uses ``fetch_plain``. Only Ikyu still needs ``BrowserSession``.
"""
import atexit
import base64
import gzip
import hashlib
import http.client
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from contextlib import contextmanager, nullcontext
from urllib.error import HTTPError
from tabetai.providers.transport import keepalive
from tabetai.providers.transport.cooldown import cache_dir
from tabetai.providers.transport.errors import status_error
from tabetai.providers.transport.turnstile import Turnstile

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None

try:
    from curl_cffi import requests as _curl_requests
except ImportError:
    _curl_requests = None

keepalive.install()  # the pages of one restaurant follow each other on one connection

_CURL_SESSION = None
_CURL_LOCK = threading.Lock()
_CURL_CALL_LOCK = threading.Lock()
_SECOND_SESSION = None
_SECOND_LOCK = threading.Lock()
_TWO_CONNECTIONS = {"restaurant.ikyu.com"}  # measured with the request spacing below
_IKYU_SHOP_ORDER = threading.Condition()
_IKYU_SHOP_IDS: list[str] = []
_IKYU_SHOP_DONE: set[str] = set()
_IKYU_SHOP_GEN = 0
_IKYU_SHOP_LOCAL = threading.local()
_IKYU_SHOP_WAIT_S = 3.0  # after this a shop gives up its place in the order, never its page
_HOST_STATE_LOCK = threading.Lock()
_HOST_NEXT_START: dict[str, float] = {}
_HOST_TURNS: dict[str, Turnstile] = {}
_HOST_BLOCKED: dict[str, tuple[int, float]] = {}  # host -> (status, until_monotonic)
_MEM_CACHE: dict[str, tuple[float, str]] = {}
_READING: dict[str, list] = {}  # url -> [lock, callers]
_MIN_INTERVAL_S = 0.5
# Measured without a refusal or slower answers: docs/operations/performance.md, "Request spacing".
_MEASURED_INTERVAL_S = {"www.hotpepper.jp": 0.2, "www.tablecheck.com": 0.2, "restaurant.ikyu.com": 0.25,
                        "www.google.com": 0.3, "production-booking.tablecheck.com": 0.3}
# After a pause these hosts take two requests together. The average rate stays the same.
_PAIRED_HOSTS = {"www.hotpepper.jp", "www.tablecheck.com", "www.google.com", "production-booking.tablecheck.com"}
_MAX_BODY = 8 * 1024 * 1024


def _cache_ttl(url: str) -> float:
    if "ajaxCalendar" in url or "reservable" in url or "graphql" in url:
        return 90.0
    if "/search" in url or "doBasic" in url or "/api/v2/restaurants" in url or "/api/v2/t/suggestions" in url:
        return 300.0
    return 900.0


def _cache_dir() -> str:
    return cache_dir()


def _disk_cache_path(key: str) -> str:
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    return os.path.join(_cache_dir(), "browser", digest)


def _pace_path(host: str) -> str:
    safe = re.sub(r"[^a-z0-9.-]", "_", host)
    return os.path.join(_cache_dir(), f"pace-{safe}.json")


def _pace_lock_path(host: str) -> str:
    safe = re.sub(r"[^a-z0-9.-]", "_", host)
    return os.path.join(_cache_dir(), f"pace-{safe}.lock")


def _read_disk_next_start(host: str, now_wall: float) -> float:
    try:
        with open(_pace_path(host), encoding="utf-8") as f:
            val = float(f.read().strip())
        # Ignore stale timestamps and clamp against extreme future clock skew.
        return val if now_wall < val <= now_wall + max(5.0, _MIN_INTERVAL_S * 4) else 0.0
    except (OSError, ValueError):
        return 0.0


def _write_disk_next_start(host: str, next_wall: float) -> None:
    try:
        path = _pace_path(host)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(f"{next_wall:.6f}")
        os.replace(tmp, path)
    except OSError:
        pass


def _cache_get(url: str) -> str | None:
    now_mono = time.monotonic()
    with _HOST_STATE_LOCK:
        cached = _MEM_CACHE.get(url)
        if cached and cached[0] > now_mono:
            return cached[1]
    if os.environ.get("TABETAI_NO_CACHE") == "1":
        return None
    try:
        path = _disk_cache_path(url)
        with open(path, "rb") as f:
            head, _, body = f.read().partition(b"\n")
        expires = float(head)
        if expires > time.time():
            text = body.decode("utf-8", "replace")
            remaining = max(0.0, expires - time.time())
            with _HOST_STATE_LOCK:
                _MEM_CACHE[url] = (time.monotonic() + remaining, text)
            return text
    except Exception:
        pass
    return None


def _cache_put(url: str, text: str) -> None:
    ttl = _cache_ttl(url)
    with _HOST_STATE_LOCK:
        _MEM_CACHE[url] = (time.monotonic() + ttl, text)
    if os.environ.get("TABETAI_NO_CACHE") == "1":
        return
    try:
        path = _disk_cache_path(url)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
        with open(tmp, "wb") as f:
            f.write(f"{time.time() + ttl}\n".encode("ascii"))
            f.write(text.encode("utf-8", "replace"))
        os.replace(tmp, path)
    except Exception:
        pass


def resume() -> None:
    """Forget a refusal between commands, as a new process would. Pauses on disk still count."""
    with _HOST_STATE_LOCK:
        _HOST_BLOCKED.clear()


def _rank(url: str) -> int:
    """Shop pages settle a choice, reviews add to it, and the next list page only adds spares."""
    path = urllib.parse.urlsplit(url).path
    if "GetLocalBoqProxy" in path:
        return 1  # Google takes 4 s for its newest reviews, and every rating comes before them
    return 2 if re.search(r"/bgn\d+/$", path) else 1 if "/report/" in path else 0


def _pace_and_check_host(url: str) -> str:
    """Wait for this request's turn. A refusal meanwhile stops it."""
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    with _HOST_STATE_LOCK:
        turns = _HOST_TURNS.setdefault(host, Turnstile())
    with turns.turn(url, rank=_rank(url)):
        _wait_for_start(host, url)
    return host


@contextmanager
def paced(url: str):
    """The turn of a request that its caller sends with urllib. A refusal also holds later requests to the host."""
    host = _pace_and_check_host(url)
    try:
        yield
    except HTTPError as error:
        _record_host_error(host, error.code, error.headers.get("Retry-After") if error.headers else None)
        raise


def _wait_for_start(host: str, url: str) -> None:
    interval = min(_MIN_INTERVAL_S, _MEASURED_INTERVAL_S.get(host, _MIN_INTERVAL_S))
    lock = None
    wait = 0.0
    try:
        if interval > 0:
            os.makedirs(_cache_dir(), exist_ok=True)
            lock = open(_pace_lock_path(host), "a+")
            if fcntl is not None:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        now = time.monotonic()
        now_wall = time.time()
        with _HOST_STATE_LOCK:
            blocked = _HOST_BLOCKED.get(host)
            if blocked:
                status, until = blocked
                if until == 0.0 or now < until:
                    raise status_error(url, status, f"{host} refused earlier requests", None)
                _HOST_BLOCKED.pop(host, None)
            next_t = _HOST_NEXT_START.get(host, 0.0)
            if interval > 0:
                disk_next = _read_disk_next_start(host, now_wall)
                if disk_next > now_wall:
                    next_t = max(next_t, now + (disk_next - now_wall))
            wait = next_t - now - (interval if host in _PAIRED_HOSTS else 0)
            scheduled = max(now, next_t) + interval
            _HOST_NEXT_START[host] = scheduled
            if interval > 0:
                _write_disk_next_start(host, now_wall + (scheduled - now))
    finally:
        if lock is not None:
            if fcntl is not None:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
            lock.close()
    if wait > 0:
        time.sleep(wait)
        with _HOST_STATE_LOCK:  # another request may have been refused meanwhile
            blocked = _HOST_BLOCKED.get(host)
        if blocked:
            raise status_error(url, blocked[0], f"{host} refused earlier requests", None)


def _record_host_error(host: str, status: int, retry_after: str | None = None) -> None:
    if status not in (401, 403, 429):
        return
    until = 0.0
    if status == 429:
        try:
            sec = max(5.0, min(float(retry_after or 60), 900.0))
        except ValueError:
            sec = 60.0
        until = time.monotonic() + sec
    with _HOST_STATE_LOCK:
        _HOST_BLOCKED[host] = (status, until)


def _raise_for_status(host: str, url: str, status: int, retry_after: str | None = None) -> None:
    """Stop on any failed answer. A refusal also holds later requests to the host."""
    if status < 400:
        return
    _record_host_error(host, status, retry_after)
    error = status_error(url, status, "Provider request failed", None)
    if retry_after:
        error.payload = {"error": str(error), "retry_after_s": retry_after}
    raise error


@contextmanager
def _one_reader(url: str):
    """Let one caller read a page while others that want the same page wait for its copy."""
    with _HOST_STATE_LOCK:
        entry = _READING.setdefault(url, [threading.Lock(), 0])
        entry[1] += 1
    try:
        with entry[0]:
            yield
    finally:
        with _HOST_STATE_LOCK:
            entry[1] -= 1
            if not entry[1]:
                del _READING[url]


def fetch_plain(url: str, *, headers: dict[str, str] | None = None, timeout: float = 25.0, cache: bool = True) -> str:
    """Read one public page as an ordinary client that does not pose as a browser."""
    if not cache:
        return _read_plain(url, headers, timeout)
    with _one_reader(url):
        with _HOST_STATE_LOCK:
            cached = _MEM_CACHE.get(url)
        if cached and cached[0] > time.monotonic():
            return cached[1]
        text = _read_plain(url, headers, timeout)
        with _HOST_STATE_LOCK:
            _MEM_CACHE[url] = (time.monotonic() + _cache_ttl(url), text)
        return text


def _read_plain(url: str, headers: dict[str, str] | None, timeout: float) -> str:
    host = _pace_and_check_host(url)
    request = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (compatible; restaurant-lookup/1.0)",
        "Accept-Encoding": "gzip",
        **(headers or {}),
    })
    try:
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            body = reply.read(_MAX_BODY)
            if reply.headers.get("Content-Encoding") == "gzip":
                body = gzip.decompress(body)
    except HTTPError as error:
        error.close()
        _raise_for_status(host, url, error.code, error.headers.get("Retry-After") if error.headers else None)
        raise
    return body.decode("utf-8", "replace")


def order_ikyu_shop_reads(ids):
    """Give later Ikyu shop pages the curl lock only after earlier mixed shops have taken theirs."""
    global _IKYU_SHOP_GEN
    wanted = [str(vid) for vid in ids if vid]
    with _IKYU_SHOP_ORDER:
        _IKYU_SHOP_GEN += 1
        _IKYU_SHOP_IDS[:] = wanted
        _IKYU_SHOP_DONE.clear()
        _IKYU_SHOP_ORDER.notify_all()


def finish_ikyu_shop_read(restaurant_id):
    """A mixed Ikyu shop that will not fetch, or has finished, must not hold later shops."""
    vid = str(restaurant_id or "")
    if not vid:
        return
    with _IKYU_SHOP_ORDER:
        if vid in _IKYU_SHOP_IDS:
            _IKYU_SHOP_DONE.add(vid)
            _IKYU_SHOP_ORDER.notify_all()


@contextmanager
def ikyu_shop_page(restaurant_id):
    """Let better-ranked mixed Ikyu shops finish their pages first, for a limited time."""
    vid = str(restaurant_id or "")
    held = getattr(_IKYU_SHOP_LOCAL, "vid", None)
    if not vid or held == vid:
        yield
        return
    with _IKYU_SHOP_ORDER:
        gen = _IKYU_SHOP_GEN
        if vid in _IKYU_SHOP_IDS:
            earlier = _IKYU_SHOP_IDS[: _IKYU_SHOP_IDS.index(vid)]
            _IKYU_SHOP_ORDER.wait_for(
                lambda: _IKYU_SHOP_GEN != gen or all(other in _IKYU_SHOP_DONE for other in earlier),
                timeout=_IKYU_SHOP_WAIT_S,
            )
    _IKYU_SHOP_LOCAL.vid = vid
    try:
        yield
        finish_ikyu_shop_read(vid)  # the answer is in, so the next shop need not wait for its parsing
    finally:
        _IKYU_SHOP_LOCAL.vid = None


def _get_curl_session():
    global _CURL_SESSION
    if _curl_requests is None:
        return None
    with _CURL_LOCK:
        if _CURL_SESSION is None:
            _CURL_SESSION = _curl_requests.Session(impersonate="chrome")
        return _CURL_SESSION


def _second_session():
    global _SECOND_SESSION
    if _SECOND_SESSION is None:
        _SECOND_SESSION = _curl_requests.Session(impersonate="chrome")
    return _SECOND_SESSION


@contextmanager
def _connection(host, session):
    """A session for one request, as a session answers one at a time. A measured site may use a second one."""
    if host not in _TWO_CONNECTIONS or _curl_requests is None:
        with _CURL_CALL_LOCK:
            yield session
    elif _CURL_CALL_LOCK.acquire(blocking=False):
        try:
            yield session
        finally:
            _CURL_CALL_LOCK.release()
    else:
        with _SECOND_LOCK:
            yield _second_session()


_CHROME_CANDIDATES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "google-chrome",
    "chromium",
    "chromium-browser",
)


def find_chrome_executable() -> str | None:
    """Locate an installed Chrome/Chromium executable."""
    env_path = (os.environ.get("TABETAI_CHROME_PATH") or "").strip()
    if env_path and os.path.exists(env_path):
        return env_path
    for candidate in _CHROME_CANDIDATES:
        if os.path.sep in candidate:
            if os.path.exists(candidate):
                return candidate
        else:
            found = shutil.which(candidate)
            if found:
                return found
    return None


def _ws_connect(host: str, port: int, path: str, timeout: float = 15.0) -> socket.socket:
    sock = socket.create_connection((host, port), timeout=timeout)
    key = base64.b64encode(os.urandom(16)).decode("ascii")
    req = (
        f"GET {path} HTTP/1.1\r\n"
        f"Host: {host}:{port}\r\n"
        f"Upgrade: websocket\r\n"
        f"Connection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {key}\r\n"
        f"Sec-WebSocket-Version: 13\r\n\r\n"
    )
    sock.sendall(req.encode("ascii"))
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = sock.recv(4096)
        if not chunk:
            raise OSError("CDP WebSocket handshake closed")
        buf += chunk
    if b"101 " not in buf.split(b"\r\n", 1)[0]:
        raise OSError("CDP WebSocket handshake failed")
    return sock


def _ws_send(sock: socket.socket, text: str) -> None:
    data = text.encode("utf-8")
    mask = os.urandom(4)
    header = bytearray([0x81])
    n = len(data)
    if n < 126:
        header.append(0x80 | n)
    elif n < 65536:
        header.append(0x80 | 126)
        header.extend(struct.pack("!H", n))
    else:
        header.append(0x80 | 127)
        header.extend(struct.pack("!Q", n))
    header.extend(mask)
    masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
    sock.sendall(bytes(header) + masked)


def _ws_recv(sock: socket.socket) -> str:
    def read_exact(n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            chunk = sock.recv(n - len(buf))
            if not chunk:
                raise EOFError("CDP WebSocket closed")
            buf += chunk
        return buf

    while True:
        b1, b2 = read_exact(2)
        opcode = b1 & 0x0F
        n = b2 & 0x7F
        if n == 126:
            n = struct.unpack("!H", read_exact(2))[0]
        elif n == 127:
            n = struct.unpack("!Q", read_exact(8))[0]
        if b2 & 0x80:
            read_exact(4)
        payload = read_exact(n)
        if opcode == 0x8:
            raise EOFError("CDP WebSocket closed by peer")
        if opcode == 0x9:
            # Respond to ping with pong
            _ws_send_pong(sock, payload)
            continue
        if opcode == 0xA:
            continue
        return payload.decode("utf-8", "replace")


def _ws_send_pong(sock: socket.socket, payload: bytes) -> None:
    mask = os.urandom(4)
    header = bytearray([0x8A, 0x80 | min(len(payload), 125)])
    header.extend(mask)
    masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload[:125]))
    sock.sendall(bytes(header) + masked)


class BrowserSession:
    """Reusable Chrome CDP session for a single headless/offscreen mode."""

    def __init__(self, *, headless: bool = True, timeout: float = 25.0):
        self._headless = headless
        self._timeout = timeout
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._profile_dir: str | None = None
        self._sock: socket.socket | None = None
        self._msg_id = 0
        self._origin: str | None = None

    def _ensure_started(self) -> None:
        if self._proc is not None and self._proc.poll() is None and self._sock is not None:
            return
        self.close()
        if os.environ.get("TABETAI_ALLOW_CHROME") != "1":
            raise RuntimeError(
                "curl_cffi is unavailable and Chrome fallback is disabled "
                "(install curl_cffi[cffi] or set TABETAI_ALLOW_CHROME=1 for headless Chrome)."
            )
        chrome = find_chrome_executable()
        if not chrome:
            raise RuntimeError(
                "Google Chrome / Chromium is required for browser-backed provider requests "
                "(set TABETAI_CHROME_PATH if installed in a custom location)."
            )
        self._profile_dir = tempfile.mkdtemp(prefix="tabetai_cdp_")
        args = [
            chrome,
            "--remote-debugging-port=0",
            f"--user-data-dir={self._profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-networking",
            "--disable-sync",
        ]
        args.append("--headless=new")
        args.append("about:blank")

        self._proc = subprocess.Popen(
            args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE
        )
        port = None
        deadline = time.monotonic() + 12.0
        while time.monotonic() < deadline and self._proc.stderr is not None:
            line = self._proc.stderr.readline().decode("utf-8", "replace")
            if not line:
                if self._proc.poll() is not None:
                    break
                continue
            m = re.search(r"ws://127\.0\.0\.1:(\d+)/", line)
            if m:
                port = int(m.group(1))
                break
        if port is None:
            self.close()
            raise RuntimeError("Failed to start Chrome CDP session")

        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            conn.request("GET", "/json")
            targets = json.loads(conn.getresponse().read())
        finally:
            conn.close()
        page = next((t for t in targets if t.get("type") == "page"), targets[0])
        ws_path = urllib.parse.urlsplit(page["webSocketDebuggerUrl"]).path
        self._sock = _ws_connect("127.0.0.1", port, ws_path, timeout=self._timeout)
        self._call("Page.enable")
        self._origin = None

    def _call(self, method: str, params: dict | None = None) -> dict:
        if self._sock is None:
            raise RuntimeError("CDP socket not connected")
        self._msg_id += 1
        req_id = self._msg_id
        _ws_send(self._sock, json.dumps({"id": req_id, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(_ws_recv(self._sock))
            if msg.get("id") == req_id:
                if "error" in msg:
                    raise RuntimeError(f"CDP {method} failed: {msg['error']}")
                return msg.get("result", {})

    def _wait_ready(self, wait_ms: int = 2500) -> None:
        deadline = time.monotonic() + max(0.5, wait_ms / 1000.0)
        while time.monotonic() < deadline:
            res = self._call(
                "Runtime.evaluate",
                {"expression": "document.readyState", "returnByValue": True},
            )
            if (res.get("result") or {}).get("value") == "complete":
                time.sleep(0.6)
                return
            time.sleep(0.2)

    def navigate_html(self, url: str, *, wait_ms: int = 3000) -> str:
        """Fetch rendered/public HTML via curl_cffi (pure HTTP, cached & paced) or Chrome CDP fallback."""
        with _one_reader(url):
            return self._navigate_html(url, wait_ms)

    def _navigate_html(self, url: str, wait_ms: int) -> str:
        cached = _cache_get(url)
        if cached is not None:
            return cached
        curl_sess = _get_curl_session()
        if curl_sess is not None:
            host = _pace_and_check_host(url)
            with _connection(host, curl_sess) as connection:
                resp = connection.get(url, timeout=self._timeout)
            _raise_for_status(host, url, int(resp.status_code), resp.headers.get("Retry-After"))
            if int(resp.status_code) == 200:
                _cache_put(url, resp.text)
            return resp.text
        with self._lock:
            self._open(url, wait_ms)
            res = self._call(
                "Runtime.evaluate",
                {"expression": "document.documentElement.outerHTML", "returnByValue": True},
            )
            text = (res.get("result") or {}).get("value") or ""
            _cache_put(url, text)
            return text

    def _open(self, url: str, wait_ms: int) -> None:
        """Load one page in Chrome under the same pacing and stop rules as plain HTTP."""
        host = _pace_and_check_host(url)
        self._ensure_started()
        self._origin = None
        self._call("Page.navigate", {"url": url})
        self._wait_ready(wait_ms)
        res = self._call("Runtime.evaluate", {
            "expression": "(performance.getEntriesByType('navigation')[0] || {}).responseStatus || 0",
            "returnByValue": True})
        _raise_for_status(host, url, int((res.get("result") or {}).get("value") or 0))
        self._origin = "{0.scheme}://{0.netloc}".format(urllib.parse.urlsplit(url))

    def fetch_text(
        self,
        origin_url: str,
        target_url: str,
        *,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        body: str | None = None,
        wait_ms: int = 2500,
    ) -> tuple[int, str]:
        """Execute a same-origin request via curl_cffi (pure HTTP, paced) or Chrome CDP fallback."""
        cacheable = method.upper() == "GET" and body is None
        with _one_reader(target_url) if cacheable else nullcontext():
            return self._fetch_text(origin_url, target_url, method, headers, body, wait_ms, cacheable)

    def _fetch_text(self, origin_url, target_url, method, headers, body, wait_ms, cacheable) -> tuple[int, str]:
        if cacheable:
            cached = _cache_get(target_url)
            if cached is not None:
                return 200, cached
        curl_sess = _get_curl_session()
        if curl_sess is not None:
            host = _pace_and_check_host(target_url)
            origin = "{0.scheme}://{0.netloc}".format(urllib.parse.urlsplit(origin_url))
            req_headers = {
                "Referer": origin_url,
                **(headers or {}),
            }
            if method.upper() not in ("GET", "HEAD"):
                req_headers.setdefault("Origin", origin)
            with _connection(host, curl_sess) as connection:
                resp = connection.request(
                    method,
                    target_url,
                    headers=req_headers,
                    data=body,
                    timeout=self._timeout,
                )
            status = int(resp.status_code)
            _raise_for_status(host, target_url, status, resp.headers.get("Retry-After"))
            if cacheable and status == 200:
                _cache_put(target_url, resp.text)
            return status, resp.text
        with self._lock:
            self._ensure_started()
            if self._origin != "{0.scheme}://{0.netloc}".format(urllib.parse.urlsplit(origin_url)):
                self._open(origin_url, wait_ms)
            host = _pace_and_check_host(target_url)

            opts: dict = {"method": method, "credentials": "same-origin"}
            if headers:
                opts["headers"] = headers
            if body is not None:
                opts["body"] = body

            expr = (
                "(async () => {"
                f"const r = await fetch({json.dumps(target_url)}, {json.dumps(opts)});"
                "const t = await r.text();"
                "return JSON.stringify({status: r.status, retry: r.headers.get('retry-after'), text: t});"
                "})()"
            )
            res = self._call(
                "Runtime.evaluate",
                {"expression": expr, "awaitPromise": True, "returnByValue": True},
            )
            val = (res.get("result") or {}).get("value")
            if not val:
                raise RuntimeError(f"Browser fetch returned empty result for {target_url}")
            parsed = json.loads(val)
            status = int(parsed.get("status", 0))
            _raise_for_status(host, target_url, status, parsed.get("retry"))
            text = str(parsed.get("text", ""))
            if cacheable and status == 200:
                _cache_put(target_url, text)
            return status, text

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if self._proc is not None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=4)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None
        if self._profile_dir is not None:
            shutil.rmtree(self._profile_dir, ignore_errors=True)
            self._profile_dir = None
        self._origin = None


_HEADLESS_SESSION = BrowserSession(headless=True)
_OFFSCREEN_SESSION = BrowserSession(headless=False)
atexit.register(_HEADLESS_SESSION.close)
atexit.register(_OFFSCREEN_SESSION.close)


def get_session(*, headless: bool = True) -> BrowserSession:
    return _HEADLESS_SESSION if headless else _OFFSCREEN_SESSION

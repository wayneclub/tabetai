"""One machine-wide turn for a signed-out provider host.

urllib opens a new HTTPS connection for every answer unless the caller reuses
one. Concurrent commands also used to ignore each other's gaps. This turn
holds a lock for the host, waits out the shared gap, and refuses to send
while that provider is paused.
"""

from contextlib import contextmanager
import os
from pathlib import Path
import re
import threading
import time
from urllib.parse import urlsplit
import urllib.request

from tabetai.providers.transport import keepalive
from tabetai.providers.transport.cooldown import Cooldown, cache_dir
from tabetai.providers.transport.errors import status_error

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None

DEFAULT_INTERVAL_S = 0.5  # unmeasured signed-out hosts; same floor as browser_http
INTERVALS = {
    "api.place.naver.com": 0.1,  # 24 serial GraphQL calls on 2026-12-28 all answered
}
_GATE = threading.Lock()

keepalive.install()


def interval_for(host: str) -> float:
    return INTERVALS.get((host or "").lower(), DEFAULT_INTERVAL_S)


def _safe(host: str) -> str:
    return re.sub(r"[^a-z0-9.-]", "_", (host or "default").lower())


def pace_path(host: str) -> Path:
    return Path(cache_dir()) / f"pace-{_safe(host)}.json"


def lock_path(host: str) -> Path:
    return Path(cache_dir()) / f"pace-{_safe(host)}.lock"


def _wait_for_gap(host: str) -> None:
    interval = interval_for(host)
    now = time.time()
    try:
        nxt = float(pace_path(host).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        nxt = 0.0
    wait = nxt - now
    if 0 < wait <= max(5.0, interval * 4):
        time.sleep(wait)


def _mark_gap(host: str) -> None:
    try:
        path = pace_path(host)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(f".{os.getpid()}.tmp")
        temporary.write_text(f"{time.time() + interval_for(host):.6f}", encoding="utf-8")
        temporary.replace(path)
    except OSError:
        pass


@contextmanager
def turn(url: str, provider: str | None = None):
    """Hold this host for one request, including other Tabetai processes."""
    host = (urlsplit(url).hostname or "").lower()
    root = Path(cache_dir())
    root.mkdir(parents=True, exist_ok=True)
    handle = open(lock_path(host), "a+")
    try:
        if fcntl is not None:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        with _GATE:
            if provider:
                pause = Cooldown(provider, directory=str(root))
                if pause.remaining():
                    raise status_error(url, 429, "Waiting after a recent request limit", None)
            _wait_for_gap(host)
            try:
                yield host
            finally:
                _mark_gap(host)
    finally:
        if fcntl is not None:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()


@contextmanager
def urlopen(request: urllib.request.Request, timeout: float, provider: str | None = None):
    """Send one read-only request on a reused connection, after the host turn."""
    if request.get_method() == "POST":
        keepalive.read_only(request)
    host = (urlsplit(request.full_url).hostname or "").lower()
    if provider and host:
        keepalive.warm_host(provider, host)
    with turn(request.full_url, provider):
        with urllib.request.urlopen(request, timeout=timeout) as response:
            yield response

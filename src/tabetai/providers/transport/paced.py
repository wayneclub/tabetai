"""One machine-wide turn for a signed-out provider host.

A turn spaces the starts of requests to one host across threads and Tabetai
processes, and sends nothing while that provider is paused. Hosts never wait
for each other. A 429 pauses the provider here, so an adapter that carries on
without a part cannot hide it.
"""

from collections import defaultdict
from contextlib import contextmanager
import os
from pathlib import Path
import re
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
import urllib.request

from tabetai.providers.transport import keepalive
from tabetai.providers.transport.cooldown import Cooldown, pause_dir, refusal
from tabetai.providers.transport.errors import status_error
from tabetai.providers.transport.machine_lock import machine_lock

DEFAULT_INTERVAL_S = 0.5  # unmeasured signed-out hosts; same floor as browser_http
INTERVALS = {
    "api.place.naver.com": 0.1,  # 24 serial GraphQL calls on 2026-12-28 all answered
}
ONE_AT_A_TIME = {"api.place.naver.com"}  # its short gap was only measured without overlap
_HOST_LOCKS = defaultdict(threading.Lock)
_NEXT_START: dict[str, float] = {}  # for a cache that cannot be written

keepalive.install()


def interval_for(host: str) -> float:
    return INTERVALS.get((host or "").lower(), DEFAULT_INTERVAL_S)


def _own_limits(provider: str) -> bool:
    from tabetai.providers.profiles import PROFILES
    return any(p.name == provider and p.own_limits for p in PROFILES)


def _safe(host: str) -> str:
    return re.sub(r"[^a-z0-9.-]", "_", (host or "default").lower())


def pace_path(host: str) -> Path:
    return Path(pause_dir()) / f"pace-{_safe(host)}.json"


def lock_path(host: str) -> Path:
    return Path(pause_dir()) / f"pace-{_safe(host)}.lock"


def _wait_for_gap(host: str) -> None:
    try:
        shared = float(pace_path(host).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        shared = 0.0
    longest = max(5.0, interval_for(host) * 4)  # a later time means that the clock was changed
    now = time.time()
    wait = max((start - now for start in (shared, _NEXT_START.get(host, 0.0)) if start - now <= longest), default=0.0)
    if wait > 0:
        time.sleep(wait)


def _mark_gap(host: str) -> None:
    _NEXT_START[host] = time.time() + interval_for(host)
    try:
        path = pace_path(host)
        temporary = path.with_suffix(f".{os.getpid()}.tmp")
        temporary.write_text(f"{_NEXT_START[host]:.6f}", encoding="utf-8")
        temporary.replace(path)
    except OSError:
        pass


def _stop_while_paused(url: str, provider: str | None) -> None:
    if provider and Cooldown(provider).remaining():
        raise status_error(url, 429, "Waiting after a recent request limit", None)


@contextmanager
def turn(url: str, provider: str | None = None):
    """Wait for this host's next start, including starts of other Tabetai processes."""
    host = (urlsplit(url).hostname or "").lower()
    with _HOST_LOCKS[host], machine_lock(lock_path(host)):
        _stop_while_paused(url, provider)
        _wait_for_gap(host)
        _stop_while_paused(url, provider)  # another request may have been limited meanwhile
        _mark_gap(host)
        if host in ONE_AT_A_TIME:
            try:
                yield host
            finally:
                _mark_gap(host)
            return
    yield host


@contextmanager
def urlopen(request: urllib.request.Request, timeout: float, provider: str | None = None):
    """Send one read-only request on a reused connection, after the host turn."""
    if request.get_method() == "POST":
        keepalive.read_only(request)
    host = (urlsplit(request.full_url).hostname or "").lower()
    if provider and host:
        keepalive.warm_host(provider, host)
    with turn(request.full_url, provider):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                yield response
        except HTTPError as error:
            if provider and error.code == 429 and not Cooldown(provider).remaining():
                Cooldown(provider).start(refusal(error)[1])
            elif provider and error.code in (401, 403) and not _own_limits(provider):
                Cooldown(provider).refuse()
            raise

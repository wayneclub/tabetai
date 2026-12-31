"""When the next request to a host may start: the one place that spaces requests.

A turn spaces the starts of requests to one host across threads and Tabetai processes. Hosts never wait
for each other. Every way of sending uses it: `web`, `browser_http` and the Tabelog client in `http`.
"""

from contextlib import contextmanager, nullcontext
from pathlib import Path
import re
import threading
import time
from typing import NamedTuple
from urllib.parse import urlsplit

from tabetai.providers.transport.cooldown import pause_dir
from tabetai.providers.transport.disk_cache import replace_file
from tabetai.providers.transport.machine_lock import machine_lock
from tabetai.providers.transport.turnstile import Turnstile

DEFAULT_INTERVAL_S = 0.5  # hosts that nobody measured


class Rule(NamedTuple):
    interval: float
    paired: bool = False  # after a pause two requests go together. The average rate stays the same
    alone: bool = False  # the next request waits for the answer to this one


# Measured without a refusal or slower answers: docs/operations/performance.md, "Request spacing".
RULES = {
    "www.hotpepper.jp": Rule(0.2, paired=True),
    "www.tablecheck.com": Rule(0.2, paired=True),
    "production-booking.tablecheck.com": Rule(0.3, paired=True),
    "www.google.com": Rule(0.3, paired=True),
    "restaurant.ikyu.com": Rule(0.25),
    "api.place.naver.com": Rule(0.1, alone=True),  # only measured without overlap
    "tabelog.com": Rule(0.1),  # account and booking pages. The client in `http` brings its own interval
    "www.thefork.com": Rule(0.5, alone=True),  # public GraphQL gateway
    "www.reztoran.com": Rule(0.3, alone=True),  # directory and detail HTML
    "widget.reztoran.com": Rule(0.3, alone=True),  # booking widget and availability API
    "eatapp.co": Rule(0.3, alone=True),  # directory, detail, and live reserve HTML
    "www.zomato.com": Rule(0.4, alone=True),  # webroutes JSON API
}
SLOWER_S = 1800  # a host that limited requests is asked more slowly for this long
SLOWEST_INTERVAL_S = 1.0
_TURNS: dict[str, Turnstile] = {}
_TURNS_LOCK = threading.Lock()
_NEXT_START: dict[str, float] = {}  # by host, on the monotonic clock


def rule_for(host: str) -> Rule:
    rule = RULES.get((host or "").lower(), Rule(DEFAULT_INTERVAL_S))
    return rule._replace(interval=min(rule.interval, DEFAULT_INTERVAL_S))


def slow_down(host: str) -> None:
    """After a limit: later commands leave three times the usual space between requests to this host, one at a time."""
    replace_file(pace_path(host, ending="slow"), f"{int(time.time() + SLOWER_S)}".encode())


def _careful(host: str, rule: Rule) -> Rule:
    try:
        until = float(pace_path(host, ending="slow").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return rule
    if not 0 < until - time.time() <= SLOWER_S:
        return rule
    return Rule(min(SLOWEST_INTERVAL_S, max(rule.interval, 0.1) * 3), alone=rule.alone)


def pace_path(host: str, directory=None, ending="json") -> Path:
    safe = re.sub(r"[^a-z0-9.-]", "_", (host or "default").lower())
    return Path(directory or pause_dir()) / f"pace-{safe}.{ending}"


def _shared_start(path: Path, interval: float, now: float) -> float:
    """The start that other processes left free. A time far ahead means that the clock was changed."""
    try:
        start = float(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0.0
    return start if now < start <= now + max(5.0, interval * 4) else 0.0


def reserve(host: str, interval: float, earliest: float = 0.0, *, directory=None) -> float:
    """Take the next free start among all processes, on the monotonic clock. The one after it is `interval` later."""
    path = pace_path(host, directory)
    with machine_lock(pace_path(host, directory, "lock")):
        now, wall = time.monotonic(), time.time()
        shared = _shared_start(path, interval, wall)
        start = max(now, earliest, now + shared - wall if shared else now)
        replace_file(path, f"{wall + start + interval - now:.6f}".encode())
    return start


def _wait(host: str, rule: Rule) -> None:
    if rule.interval <= 0:
        return
    start = reserve(host, rule.interval, _NEXT_START.get(host, 0.0))
    _NEXT_START[host] = start + rule.interval
    wait = start - time.monotonic() - (rule.interval if rule.paired else 0)
    if wait > 0:
        time.sleep(wait)


@contextmanager
def turn(url: str, *, rank: int = 0, stopped=lambda: None):
    """Hold this request until its host may be asked, lower ranks first. `stopped` raises while the site wants no request."""
    host = (urlsplit(url).hostname or "").lower()
    rule = _careful(host, rule_for(host))
    with _TURNS_LOCK:
        turns = _TURNS.setdefault(host, Turnstile())
    with turns.turn(url, rank), machine_lock(pace_path(host, ending="alone")) if rule.alone else nullcontext():
        stopped()
        _wait(host, rule)
        stopped()  # another request may have been refused meanwhile
        if rule.alone:
            try:
                yield host
            finally:
                _NEXT_START[host] = time.monotonic() + rule.interval
                replace_file(pace_path(host), f"{time.time() + rule.interval:.6f}".encode())
            return
    yield host

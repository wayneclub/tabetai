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
    "nominatim.openstreetmap.org": Rule(1.0, alone=True),  # its usage policy: one request a second at most
}
SLOWER_S = 1800  # a host that limited requests is asked more slowly for this long
SLOWEST_INTERVAL_S = 1.0
_TURNS: dict[str, Turnstile] = {}
_TURNS_LOCK = threading.Lock()
_NEXT_START: dict[str, float] = {}  # by host, on the monotonic clock
_first = False
FARTHEST_S = 5.0  # a shared start further ahead than this means that the clock was changed


@contextmanager
def in_front():
    """The user waits for this work: it need not stand behind the requests that other processes have lined up."""
    global _first
    before, _first = _first, True
    try:
        yield
    finally:
        _first = before


def rule_for(host: str) -> Rule:
    rule = RULES.get((host or "").lower(), Rule(DEFAULT_INTERVAL_S))
    return rule if rule.interval >= SLOWEST_INTERVAL_S <= 2 * DEFAULT_INTERVAL_S else rule._replace(interval=min(rule.interval, DEFAULT_INTERVAL_S))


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
    return start if now < start <= now + max(FARTHEST_S, interval * 4) else 0.0


def reserve(host: str, interval: float, earliest: float = 0.0, *, directory=None, first=False) -> float:
    """Take the next free start among all processes, on the monotonic clock. The one after it is `interval` later.

    With `first` it stands behind the other first ones only. Every later start moves back by one `interval`, so the
    host gets no more requests over the length of the queue."""
    path = pace_path(host, directory)
    with machine_lock(pace_path(host, directory, "lock")):
        now, wall = time.monotonic(), time.time()
        shared = _shared_start(path, interval, wall)
        if first:
            lane = pace_path(host, directory, "first")
            ahead = _shared_start(lane, interval, wall)
            start = max(now, earliest, now + min(shared, max(ahead, wall)) - wall if shared else now)
            replace_file(lane, f"{wall + start + interval - now:.6f}".encode())
            after = max(wall + start - now, min(shared, wall + FARTHEST_S - interval - 0.1)) + interval
        else:
            start = max(now, earliest, now + shared - wall if shared else now)
            after = wall + start + interval - now
        replace_file(path, f"{after:.6f}".encode())
    return start


def _wait(host: str, rule: Rule) -> None:
    if rule.interval <= 0:
        return
    first = _first and not rule.alone and rule == rule_for(host)  # a host that limited us keeps one queue
    start = reserve(host, rule.interval, _NEXT_START.get(host, 0.0), first=first)
    _NEXT_START[host] = start + rule.interval
    wait = start - time.monotonic() - (rule.interval if rule.paired and not first else 0)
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

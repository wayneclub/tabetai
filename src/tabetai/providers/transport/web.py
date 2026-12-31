"""The way out for every request that needs no imitated browser.

- `urlopen` asks a platform: the host's turn, its pause after a limit, and a reused connection.
- `page` is `urlopen` for a text page, kept in memory, so two readers of one page send one request.
- `once` sends a request as it is: our own services, and requests that change something.

`browser_http` imitates a browser for the sites that refuse this, and `http` serves Tabelog lists and photos.
All of them take their turn in `host_turn`. No other module may open a connection (tests/test_one_way_out.py).
"""

from contextlib import contextmanager
import gzip
import math
import re
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
import urllib.request

from tabetai.providers.transport import host_turn, keepalive
from tabetai.providers.transport.connections import NoRedirect
from tabetai.providers.transport.cooldown import Cooldown, refusal
from tabetai.providers.transport.disk_cache import DiskCache
from tabetai.providers.transport.errors import status_error

keepalive.install()  # the pages of one restaurant follow each other on one connection

_MAX_BODY = 8 * 1024 * 1024
_SHORT_PAGE = 5000  # a check for visitors is shorter than any shop page
_STATE_LOCK = threading.Lock()
_BLOCKED: dict[str, tuple[int, float]] = {}  # host -> (status, until_monotonic, or 0 for the whole command)
_PAGES: dict[str, tuple[float, str]] = {}  # url -> (until_monotonic, text)
_READING: dict[str, list] = {}  # url -> [lock, callers]
_AHEAD = threading.local()
_SAVED = DiskCache("pages")
_NOT_SAVED = "www.google.com"  # its pages hold what guests wrote, which is never stored


# ---- a site that refused ----
def resume() -> None:
    """Forget a refusal between commands, as a new process would. Pauses on disk still count."""
    with _STATE_LOCK:
        _BLOCKED.clear()


def refused(host: str, status: int, retry_after=None) -> None:
    """Hold later requests of this command to a host that answered 401, 403 or 429."""
    if status not in (401, 403, 429):
        return
    until = 0.0
    if status == 429:
        try:
            wait = max(5.0, min(float(retry_after or 60), 900.0))
        except ValueError:
            wait = 60.0
        until = time.monotonic() + wait
    with _STATE_LOCK:
        _BLOCKED[host] = status, until
    if status == 429:  # after the stop above, so that no waiting request slips through
        host_turn.slow_down(host)


def _stop_if_refused(url: str) -> None:
    host = (urlsplit(url).hostname or "").lower()
    with _STATE_LOCK:
        status, until = _BLOCKED.get(host, (0, 0.0))
        if until and until <= time.monotonic():
            del _BLOCKED[host]
            return
    if status:
        # It may be reported before the refused request itself, so it names the same wait.
        wait = math.ceil(until - time.monotonic()) if until else None
        raise status_error(url, status, f"{host} refused earlier requests", wait)


def _stop_if_paused(url: str, provider: str) -> None:
    if Cooldown(provider).remaining():
        raise status_error(url, 429, "Waiting after a recent request limit")


# ---- the turn ----
@contextmanager
def ahead():
    """Send what this thread asks for before all that waits: a slow answer that has time only if it starts now."""
    _AHEAD.on = True
    try:
        yield
    finally:
        _AHEAD.on = False


@contextmanager
def read_until(deadline):
    """Bound optional reads, including time waiting for a host turn."""
    previous = getattr(_AHEAD, "deadline", None)
    _AHEAD.deadline = min(previous, deadline) if previous is not None else deadline
    try:
        yield
    finally:
        _AHEAD.deadline = previous


def _rank(url: str) -> int:
    """Shop pages settle a choice, reviews add to it, and the next list page only adds spares."""
    if getattr(_AHEAD, "on", False):
        return -1
    path = urlsplit(url).path
    if "GetLocalBoqProxy" in path:
        return 1  # Google takes 4 s for its newest reviews, and every rating comes before them
    return 2 if re.search(r"/bgn\d+/$", path) else 1 if "/report/" in path else 0


def turn(url: str, provider: str | None = None):
    """Wait until the host may be asked. A named provider heeds its pause on disk, any other host this command's refusals."""
    return host_turn.turn(url, rank=_rank(url), stopped=lambda: (
        _stop_if_paused(url, provider) if provider else _stop_if_refused(url)))


def limited(provider: str, retry_after=None) -> None:
    """Pause a provider that answered 429, unless it is paused already."""
    if not Cooldown(provider).remaining():
        Cooldown(provider).start(retry_after)


def _own_limits(provider: str) -> bool:
    from tabetai.providers.profiles import PROFILES
    return any(p.name == provider and p.own_limits for p in PROFILES)


# ---- sending ----
def once(request: urllib.request.Request, timeout: float, *, follow: bool = True):
    """Send one request as it is, without a turn. `follow=False` raises a redirect as an HTTPError."""
    if follow:
        return urllib.request.urlopen(request, timeout=timeout)
    return keepalive.opener(NoRedirect()).open(request, timeout=timeout)


@contextmanager
def urlopen(request: urllib.request.Request, timeout: float, provider: str | None = None, *, follow: bool = True):
    """Send one read-only request on a reused connection, after the host's turn."""
    if request.get_method() == "POST":
        keepalive.read_only(request)
    url = request.full_url
    host = (urlsplit(url).hostname or "").lower()
    if provider and host:
        keepalive.warm_host(provider, host)
    with turn(url, provider):
        deadline = getattr(_AHEAD, "deadline", None)
        if deadline is not None:
            timeout = min(timeout, deadline - time.monotonic())
            if timeout <= 0:
                raise TimeoutError("Optional read expired before sending")
        try:
            with once(request, timeout, follow=follow) as response:
                yield response
        except HTTPError as error:
            if not provider:
                refused(host, error.code, refusal(error)[1])
            elif error.code == 429:
                limited(provider, refusal(error)[1])
                host_turn.slow_down(host)
            elif error.code in (401, 403) and not _own_limits(provider):
                Cooldown(provider).refuse()
            raise


# ---- pages ----
def age_of(url: str) -> float:
    """How long an answer may be used again, in seconds."""
    if "ajaxCalendar" in url or "reservable" in url or "graphql" in url:
        return 90.0
    if "/search" in url or "doBasic" in url or "/api/v2/restaurants" in url or "/api/v2/t/suggestions" in url:
        return 300.0
    return 900.0


def kept(url: str) -> str | None:
    with _STATE_LOCK:
        until, text = _PAGES.get(url, (0.0, None))
    return text if until > time.monotonic() else None


def keep(url: str, text: str, age: float | None = None) -> None:
    with _STATE_LOCK:
        _PAGES[url] = time.monotonic() + (age_of(url) if age is None else age), text


@contextmanager
def one_reader(url: str):
    """Let one caller read a page while others that want the same page wait for its copy."""
    with _STATE_LOCK:
        entry = _READING.setdefault(url, [threading.Lock(), 0])
        entry[1] += 1
    try:
        with entry[0]:
            yield
    finally:
        with _STATE_LOCK:
            entry[1] -= 1
            if not entry[1]:
                del _READING[url]


def page(url: str, *, headers: dict[str, str] | None = None, timeout: float = 25.0, cache: bool = True,
         provider: str | None = None) -> str:
    """Read one public page as an ordinary client that does not pose as a browser.

    A `provider` keeps a refusal to its own pause. Without one it holds all of the host for this command."""
    if not cache:
        return _read(url, headers, timeout, provider)
    with one_reader(url):
        text = kept(url)
        if text is None:
            age = age_of(url)
            key = f"{url} {sorted((headers or {}).items())}" if age > 90 and urlsplit(url).hostname != _NOT_SAVED else None
            if key and (found := _SAVED.read(key)):
                text, until = found
                age = max(0.0, until - time.time())
            else:
                text = _read(url, headers, timeout, provider)
                if key and len(text) > _SHORT_PAGE:
                    _SAVED.write(key, text, age)
            keep(url, text, age)
        return text


def failed(url: str, status: int, retry_after=None):
    """The error of a page that did not arrive. Its message to the guest names the wait the site asked for."""
    error = status_error(url, status, "Provider request failed")
    if retry_after:
        error.payload = {"error": str(error), "retry_after_s": retry_after}
    return error


def _read(url: str, headers: dict[str, str] | None, timeout: float, provider: str | None = None) -> str:
    request = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (compatible; restaurant-lookup/1.0)",
        "Accept-Encoding": "gzip",
        **(headers or {}),
    })
    try:
        with urlopen(request, timeout, provider) as reply:
            body = reply.read(_MAX_BODY)
            if reply.headers.get("Content-Encoding") == "gzip":
                body = gzip.decompress(body)
    except HTTPError as error:
        error.close()
        raise failed(url, error.code, error.headers.get("Retry-After") if error.headers else None) from error
    return body.decode("utf-8", "replace")

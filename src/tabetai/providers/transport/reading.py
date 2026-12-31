"""Send one signed-out request and read a bounded answer. Every platform client reports a refusal the same way."""

from __future__ import annotations

from collections.abc import Callable
import gzip
import io
import json
from urllib.error import HTTPError
import urllib.request
import zlib

from tabetai.providers.transport import web
from tabetai.providers.transport.cooldown import Cooldown
from tabetai.providers.transport.disk_cache import DiskCache
from tabetai.providers.transport.errors import status_error

Opener = Callable[[urllib.request.Request, float], bytes]

# How long a platform's answer is good. Seats and queues are asked for each time.
LIST_S = 3600.0
PAGE_S = 900.0  # it may say whether the place is open now
REVIEWS_S = 12 * 3600.0
_ANSWERS = DiskCache("answers")
_NEARLY_EMPTY = 300  # bytes. "Nothing found" may be a passing fault, and asking again is cheap


def reject_html(raw: bytes, url: str, label: str, *, provider: str | None = None, record_refusal: bool = False) -> None:
    """A web page in place of the asked JSON is a check for visitors. It counts as a request limit: wait, never work around it."""
    if raw.lstrip()[:1] == b"<":
        if record_refusal and provider:
            web.limited(provider)
        raise status_error(url, 429, f"{label} asks to confirm the visitor")


def reader(provider: str, most: int, *, compressed: bool = False, keep: dict[str, float] | None = None) -> Opener:
    """The usual opener of a platform: its host turn, its pause, and one byte past `most` so `send` sees a long answer.

    `keep` names the answers that later commands may use again: {part of the address or body: seconds}, first match first.
    An address that it does not name is asked for each time, so name no seats and no queue."""
    def ask(request: urllib.request.Request, timeout: float) -> bytes:
        if compressed:
            request.add_header("Accept-Encoding", "gzip")
        with web.urlopen(request, timeout, provider) as response:
            raw = response.read(most + 1)
            _stop_at_a_check(request, raw, provider)
            headers = getattr(response, "headers", None) or {}
            if compressed and len(raw) <= most and headers.get("Content-Encoding", "").lower() == "gzip":
                # Bound the expanded body too. send() rejects either overflow.
                with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
                    raw = stream.read(most + 1)
                _stop_at_a_check(request, raw, provider)
            elif len(raw) <= most and headers.get("Content-Encoding", "").lower() == "deflate":
                raw = zlib.decompressobj().decompress(raw, most + 1)
            return raw

    def open_request(request: urllib.request.Request, timeout: float) -> bytes:
        asked = f"{request.full_url} {(request.data or b'').decode('utf-8', 'replace')}"
        seconds = next((time for part, time in (keep or {}).items() if part in asked), 0)
        if not seconds:
            return ask(request, timeout)
        key = json.dumps([provider, asked, request.get_header("Accept-language")])  # other headers are made anew each time
        with web.one_reader(key):  # two threads with one question send one request
            if found := _ANSWERS.read(key):
                return found[0].encode("utf-8")
            raw = ask(request, timeout)
            if _NEARLY_EMPTY < len(raw) <= most and _is_answer(raw):
                _ANSWERS.write(key, raw.decode("utf-8"), seconds)
            return raw
    return open_request


def _is_answer(raw: bytes) -> bool:
    """Whether this is data without an error in it. A page is never kept: it may be a check for visitors."""
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError:
        return False
    return bool(data) and not any(isinstance(part, dict) and (part.get("errors") or part.get("error"))
                                  for part in (data if isinstance(data, list) else [data]))


def _stop_at_a_check(request, raw: bytes, provider: str) -> None:
    """A web page in place of the asked JSON is a check for visitors. It pauses the platform as a request limit does.

    A request that also accepts a web page may get one."""
    asked = f"{request.get_header('Accept')} {request.get_header('Content-type')}"
    if "json" in asked and "text/html" not in asked and raw[:200].lstrip().lower().startswith((b"<!doctype html", b"<html")):
        if not Cooldown(provider).remaining():
            Cooldown(provider).start()
        raise status_error(request.full_url, 429, f"{provider} answered with a web page in place of data")


def send(request: urllib.request.Request, timeout: float, opener: Opener, label: str, most: int) -> bytes:
    """Return the answer. An HTTP error keeps its status and the server's wait, and names the platform."""
    try:
        raw = opener(request, timeout)
    except HTTPError as error:
        retry_after = error.headers.get("Retry-After") if error.headers else None
        raise status_error(request.full_url, error.code, f"{label} HTTP {error.code}", retry_after) from error
    if len(raw) > most:
        raise ValueError(f"{label} response exceeded {most} bytes")
    return raw

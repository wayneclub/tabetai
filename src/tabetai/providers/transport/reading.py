"""Send one signed-out request and read a bounded answer. Every platform client reports a refusal the same way."""

from __future__ import annotations

from collections.abc import Callable
import gzip
import io
from urllib.error import HTTPError
import urllib.request

from tabetai.providers.transport import paced
from tabetai.providers.transport.cooldown import Cooldown
from tabetai.providers.transport.errors import status_error

Opener = Callable[[urllib.request.Request, float], bytes]


def reader(provider: str, most: int, *, compressed: bool = False) -> Opener:
    """The usual opener of a platform: its host turn, its pause, and one byte past `most` so `send` sees a long answer."""
    def open_request(request: urllib.request.Request, timeout: float) -> bytes:
        if compressed:
            request.add_header("Accept-Encoding", "gzip")
        with paced.urlopen(request, timeout, provider) as response:
            raw = response.read(most + 1)
            _stop_at_a_check(request, raw, provider)
            headers = getattr(response, "headers", None) or {}
            if compressed and len(raw) <= most and headers.get("Content-Encoding", "").lower() == "gzip":
                # Bound the expanded body too. send() rejects either overflow.
                with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
                    raw = stream.read(most + 1)
                _stop_at_a_check(request, raw, provider)
            return raw
    return open_request


def _stop_at_a_check(request, raw: bytes, provider: str) -> None:
    """A web page in place of the asked JSON is a check for visitors. It pauses the platform as a request limit does."""
    asked = f"{request.get_header('Accept')} {request.get_header('Content-type')}"
    if "json" in asked and raw[:200].lstrip().lower().startswith((b"<!doctype html", b"<html")):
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

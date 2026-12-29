"""Send one signed-out request and read a bounded answer. Every platform client reports a refusal the same way."""

from __future__ import annotations

from collections.abc import Callable
from urllib.error import HTTPError
import urllib.request

from tabetai.providers.transport import paced
from tabetai.providers.transport.errors import status_error

Opener = Callable[[urllib.request.Request, float], bytes]


def reader(provider: str, most: int) -> Opener:
    """The usual opener of a platform: its host turn, its pause, and one byte past `most` so `send` sees a long answer."""
    def open_request(request: urllib.request.Request, timeout: float) -> bytes:
        with paced.urlopen(request, timeout, provider) as response:
            return response.read(most + 1)
    return open_request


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

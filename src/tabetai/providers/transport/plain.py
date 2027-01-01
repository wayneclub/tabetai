"""Read one public page of a site no provider covers: small, unauthenticated and named plainly."""

import ipaddress
import socket
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import quote, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, getproxies, proxy_bypass

from tabetai.ports.menu_asset import InvalidMenuBody, validators
from tabetai.providers.transport import web

AGENT = "restaurant-booking-check/1.0"
MAX_BYTES = 2_000_000


def _public(addresses):
    if not all(ipaddress.ip_address(address.split("%")[0]).is_global for address in addresses):
        raise ValueError("Only public web pages can be read")


def _allowed(url):
    """Refuse anything but a public web host, so a link on a page cannot reach a private network."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None:
        raise ValueError("Only public web pages can be read")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    if getproxies().get(parts.scheme) and not proxy_bypass(parts.hostname):
        try:  # the proxy looks the name up, and this machine may not be able to
            found = {str(ipaddress.ip_address(parts.hostname))}
        except ValueError:
            found = set()
        if parts.hostname == "localhost" or parts.hostname.endswith((".localhost", ".local", ".internal")):
            raise ValueError("Only public web pages can be read")
        return _public(found)
    try:
        found = {entry[4][0] for entry in socket.getaddrinfo(parts.hostname, port, type=socket.SOCK_STREAM)}
    except OSError as error:
        raise ValueError("This site was not found") from error
    _public(found)


class _Redirects(HTTPRedirectHandler):
    max_redirections = 3

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if getattr(self, "same_host", False):
            original, target = urlsplit(req.full_url), urlsplit(newurl)
            if (target.scheme != "https" or target.hostname != original.hostname
                    or target.port not in (None, 443)):
                raise ValueError("The menu moved to another host")
        _allowed(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, *, timeout=12, agent=AGENT, same_host=False):
    _allowed(url)
    request = Request(quote(url, safe=":/?#[]@!$&'()*+,;=%"), headers={"User-Agent": agent, "Accept-Language": "ja"})
    try:
        redirects = _Redirects()
        redirects.same_host = same_host
        with build_opener(redirects).open(request, timeout=timeout) as answer:
            return answer.read(MAX_BYTES).decode("utf-8", "ignore")
    except HTTPException as error:
        raise OSError("The site broke off its answer") from error


class _MenuRedirects(_Redirects):
    """A validator applies only to the exact URL where it originated."""

    same_host = True
    redirected = False

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        self.redirected = True
        if redirected is not None:
            redirected.remove_header("If-none-match")
            redirected.remove_header("If-modified-since")
        return redirected


def _header_values(headers, name):
    if hasattr(headers, "get_all"):
        return headers.get_all(name, [])
    value = headers.get(name)
    return [] if value is None else [value]


def _menu_asset_metadata(answer, request, redirects, status, data=None):
    exact = not redirects.redirected and answer.geturl() == request.full_url
    headers = answer.headers or {}
    # The reusable representation has fixed request headers. Do not retain
    # validators for responses with other variant dimensions or no-store.
    vary = {x.strip().lower() for value in _header_values(headers, "Vary")
            for x in value.split(",")} - {""}
    directives = {x.strip().lower() for value in _header_values(headers, "Cache-Control")
                  for x in value.split(",")}
    no_store = any(value.partition("=")[0].strip() == "no-store" for value in directives)
    tags, modified = _header_values(headers, "ETag"), _header_values(headers, "Last-Modified")
    encodings = _header_values(headers, "Content-Encoding")
    lengths = _header_values(headers, "Content-Length")
    if (no_store or not vary <= {"accept", "user-agent", "accept-encoding", "accept-language"}
            or len(tags) > 1 or len(modified) > 1
            or any(value.strip().lower() != "identity" for value in encodings)):
        exact = False
    if status == 200:
        if _header_values(headers, "Content-Range"):
            raise InvalidMenuBody("menu source returned a partial representation")
        if lengths and (len(lengths) != 1 or not lengths[0].isdigit() or int(lengths[0]) != len(data)):
            raise InvalidMenuBody("menu source body length mismatch")
    return {"status": status, "data": data, "exact_url": exact, "no_store": no_store,
            "etag": tags[0] if len(tags) == 1 else None,
            "last_modified": modified[0] if len(modified) == 1 else None}


def _redirect_menu_request(request, error, redirects):
    location = error.headers.get("Location") or error.headers.get("URI") if error.headers else None
    if not location or len(location) > 4000 or any(ord(c) < 32 for c in location):
        raise ValueError("invalid menu redirect")
    target = urljoin(request.full_url, quote(location, safe=":/?#[]@!$&'()*+,;=%"))
    return redirects.redirect_request(request, error.fp, error.code, error.msg, error.headers, target)


def _read_menu_response(answer, request, redirects, max_bytes):
    status = answer.getcode()
    if status == 304:
        return _menu_asset_metadata(answer, request, redirects, 304)
    if status != 200 or _header_values(answer.headers or {}, "Content-Range"):
        raise InvalidMenuBody("unexpected or partial menu asset response")
    data = answer.read(max_bytes + 1)
    if not data or len(data) > max_bytes:
        raise InvalidMenuBody("menu source exceeds byte bound")
    return _menu_asset_metadata(answer, request, redirects, 200, data)


def fetch_menu_asset_response(url, *, conditional=None, timeout=8, max_bytes=12*1024*1024):
    """Read one bounded public menu representation or report HTTP 304."""
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.port not in (None, 443) or parts.username is not None:
        raise ValueError("only public HTTPS menu assets")
    _allowed(url)
    redirects = _MenuRedirects()
    conditional = validators(**(conditional or {}))
    headers = {"User-Agent": AGENT, "Accept": "application/pdf,image/*"}
    if "etag" in conditional:
        headers["If-None-Match"] = conditional["etag"]
    if "last_modified" in conditional:
        headers["If-Modified-Since"] = conditional["last_modified"]
    request = Request(quote(url, safe=":/?#[]@!$&'()*+,;=%"), headers=headers)
    # Each hop gets its own host turn. web.urlopen records 401/403/429
    # before releasing that turn, and blocks later requests to the host.
    for hop in range(redirects.max_redirections + 1):
        try:
            with web.urlopen(request, timeout, follow=False) as answer:
                return _read_menu_response(answer, request, redirects, max_bytes)
        except HTTPError as error:
            try:
                if error.code == 304:
                    return _menu_asset_metadata(error, request, redirects, 304)
                if error.code not in (301, 302, 303, 307, 308):
                    raise
                if hop == redirects.max_redirections:
                    raise ValueError("too many menu redirects")
                request = _redirect_menu_request(request, error, redirects)
            finally:
                error.close()
        except HTTPException as error:
            raise OSError("menu source broke off its answer") from error
    raise ValueError("too many menu redirects")


def fetch_menu_asset(url, *, timeout=8, max_bytes=12*1024*1024):
    """Bounded public binary read for an explicitly selected menu source."""
    result = fetch_menu_asset_response(url, timeout=timeout, max_bytes=max_bytes)
    if result["status"] != 200:
        raise ValueError("menu source has no response body")
    return result["data"]

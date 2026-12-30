"""Read one public page of a site no provider covers: small, unauthenticated and named plainly."""

import ipaddress
import socket
from http.client import HTTPException
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, getproxies, proxy_bypass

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
        _allowed(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, *, timeout=12, language="ja"):
    return read(url, timeout=timeout, language=language).decode("utf-8", "ignore")


def read(url, *, timeout=12, language="ja", most=MAX_BYTES):
    """The bytes at a public address, at most `most` of them."""
    _allowed(url)
    request = Request(quote(url, safe=":/?#[]@!$&'()*+,;=%"), headers={"User-Agent": AGENT, "Accept-Language": language})
    try:
        with build_opener(_Redirects).open(request, timeout=timeout) as answer:
            return answer.read(most)
    except HTTPException as error:
        raise OSError("The site broke off its answer") from error

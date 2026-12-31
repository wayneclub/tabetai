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


def fetch_menu_asset(url, *, timeout=8, max_bytes=12*1024*1024):
    """Bounded public binary read for an explicitly selected menu source."""
    parts=urlsplit(url)
    if parts.scheme!="https" or parts.port not in (None,443) or parts.username is not None:
        raise ValueError("only public HTTPS menu assets")
    _allowed(url)
    redirects=_Redirects(); redirects.same_host=True
    request=Request(quote(url,safe=":/?#[]@!$&'()*+,;=%"),headers={"User-Agent":AGENT,"Accept":"application/pdf,image/*"})
    try:
        with build_opener(redirects).open(request,timeout=timeout) as answer:
            data=answer.read(max_bytes+1)
    except HTTPException as error:
        raise OSError("menu source broke off its answer") from error
    if not data or len(data)>max_bytes:
        raise ValueError("menu source exceeds byte bound")
    return data

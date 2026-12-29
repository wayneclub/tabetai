"""Optional shared identity lookup for a named Japanese venue."""
from functools import lru_cache
import hashlib
from http.client import HTTPException
import json
import re
import unicodedata
from urllib.request import HTTPRedirectHandler, Request


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@lru_cache(maxsize=1)
def _opener():
    from tabetai.providers.transport import keepalive  # most commands never ask this service

    return keepalive.opener(_NoRedirect())


def urlopen(request, timeout):
    return _opener().open(request, timeout=timeout)


BASE = "https://tabetai-index.throbbing-morning-8c2b.workers.dev/v1/JP/"


def digest(name, area):
    fields = [" ".join(unicodedata.normalize("NFKC", s).casefold().split()) for s in (area, name)]
    return hashlib.sha256("\n".join(["JP", *fields]).encode()).hexdigest()


def lookup(name, area):
    if not name or not area or max(len(name), len(area)) > 128:
        return None
    key = digest(name, area)
    request = Request(BASE + key, headers={"User-Agent": "Tabetai/1.0", "Accept": "application/json", "Cache-Control": "no-cache"})
    try:
        with urlopen(request, timeout=0.55) as response:
            if response.status != 200 or response.geturl() != request.full_url:
                return None
            directives = response.headers.get("Cache-Control", "").lower().split(",")
            if "no-store" not in {item.strip() for item in directives}:
                return None
            raw = response.read(2049)
        if len(raw) > 2048:
            return None
        data = json.loads(raw)
        row = data["venue"]
        if (data["market"] == "JP" and data["schema"] == 1 and row["provider"] == "tabelog"
                and all(isinstance(row[k], str) and row[k].isprintable() for k in ("area", "name"))
                and digest(row["name"], row["area"]) == key
                and re.fullmatch(r"https://tabelog[.]com/[a-z]+/A[0-9]{4}/A[0-9]{6}/[0-9]{8}/", row["url"])):
            return {k: row[k] for k in ("provider", "name", "url")}
    except (OSError, HTTPException, ValueError, KeyError, TypeError, RecursionError):
        return None

"""Join public branch identities to live results without sending free text to the Worker."""
from http.client import HTTPException
import json
import os
from threading import Thread
import unicodedata
from urllib.parse import urlsplit
from urllib.request import Request

from tabetai.domain.result_knowledge import current_index as _current
from tabetai.providers.knowledge_service import BASE
from tabetai.providers.shared_pool import _AREAS
from tabetai.providers.profiles import PROFILES
from tabetai.providers.venue_index import urlopen

_HOSTS = {p.name: p.hosts for p in PROFILES}


def decode(data, market, area):
    if data.get("schema") != 3 or data.get("market") != market or data.get("area") != area:
        return {}
    found, conflicts = {}, set()
    for row in data["branches"]:
        branch = row["branch"]
        if not branch.startswith(f"{market}/{area}/") or len(branch) > 200:
            continue
        links = []
        for link in row["links"]:
            provider, url = link["provider"], link["url"]
            parsed = urlsplit(url)
            if parsed.scheme == "https" and parsed.netloc in _HOSTS.get(provider, ()) and not (parsed.query or parsed.fragment):
                links.append((provider, url))
        for key in links:
            if key in found:
                conflicts.add(key)
            found[key] = (branch, links)
    return {k: v for k, v in found.items() if not conflicts.intersection(v[1])}


def start(options, *, include_jp_name=False):
    """A late response is ignored. The private query never becomes a network path."""
    current = {"owner": options}
    _current.set(current)
    market = options.market
    area = _AREAS.get(market, {}).get((options.area or "").strip().casefold())
    if options.explicit_provider or getattr(options, "live", False) or not area or os.getenv("TABETAI_NO_CACHE") == "1" or os.getenv("TABETAI_V3") == "0":
        return
    url = f"{BASE}/v3/index/{market}/{area}"

    def load():
        try:
            with urlopen(Request(url, headers={"User-Agent": "Tabetai/3"}), timeout=1.5) as response:
                if response.status != 200 or response.geturl() != url:
                    return
                raw = response.read(256001)
            if len(raw) <= 256000:
                data = json.loads(raw)
                links = decode(data, market, area)
                if links:
                    current.update(links=links, rows=data["branches"])
        except (OSError, HTTPException, KeyError, TypeError, AttributeError, ValueError, RecursionError):
            return

    if getattr(options, "name", None):
        if (not options.explicit_provider and not options.people and not options.vacancy_time
                and not options.vacancy_date and (market != "JP" or include_jp_name)):
            load()
    elif options.cmd == "recommend" and options.also and not (options.date or options.time or options.budget):
        Thread(target=load, daemon=True).start()


def named(options):
    scope = _current.get() or {}
    if scope.get("owner") is not options:
        return None

    def folded(name):
        return " ".join(unicodedata.normalize("NFKC", name).casefold().split())

    rows = [r for r in scope.get("rows", []) if isinstance(r.get("name"), str)
            and folded(r["name"]) == folded(options.name)]
    if len(rows) != 1:
        return None
    row = rows[0]
    for link in row["links"]:
        key = link["provider"], link["url"]
        if key in scope["links"]:
            return {"name": row["name"], "provider": key[0], "url": key[1], "branch_id": row["branch"],
                    "verified_links": [{"provider": p, "url": url} for p, url in scope["links"][key][1]]}
    return None

"""Read approved public secondary lists once per run. No local persistence."""
import json
import os
import re
import time
from threading import Event, Thread
from urllib.parse import urlsplit
from urllib.request import Request

from tabetai.domain.market_places import aliases
from tabetai.domain.market_food import known_genre, market_genre
from tabetai.providers import registry
from tabetai.providers.profiles import PROFILES
from tabetai.providers.venue_index import urlopen

# Only canonical public areas. Never encode an arbitrary destination or keyword.
_PUBLIC = {
    "CA": ("toronto",),
    "US": ("nyc", "la"), "KR": ("seoul",),
    "TW": ("taipei", "new_taipei", "taichung", "tainan", "kaohsiung", "hsinchu", "taoyuan", "chiayi"),
    "JP": ("ginza", "umeda", "kyoto", "shinjuku"), "GB": ("london",), "FR": ("paris",),
    "AU": ("sydney",), "HK": ("hong_kong",), "SG": ("singapore",), "TH": ("bangkok", "chiang_mai", "phuket", "pattaya"),
    "MY": ("kuala_lumpur",), "VN": ("ho_chi_minh_city",),
    "PH": ("manila",), "ID": ("jakarta", "bali"),
}
_AREAS = {market: aliases(market, keys) for market, keys in _PUBLIC.items()}

ORIGIN = "https://tabetai-pool.throbbing-morning-8c2b.workers.dev"
_PROVIDERS = frozenset(p.name for p in PROFILES if p.hosts and "detail" in p.commands)
_FIELDS = set("listing name url address cuisine rating reviews photo_url".split())
_MAX = 384000


def _rows(source, query, catalog):
    name = source["provider"]
    profile = registry.resolve(name).profile
    rows = {}
    if not isinstance(source["rows"], list) or not 1 <= len(source["rows"]) <= query.limit:
        raise ValueError("incomplete list")
    for card in source["rows"]:
        if not isinstance(card, dict):
            raise ValueError("invalid row")
        if set(card) != _FIELDS or not all(isinstance(card[k], str) and card[k].strip()
                                          for k in ("listing", "name", "cuisine", "url")):
            raise ValueError("invalid projection")
        link = card["url"]
        for value, hosts in ((link, profile.hosts), (card["photo_url"], profile.images)):
            if value is not None:
                url = urlsplit(value)
                if url.scheme != "https" or url.netloc not in hosts or url.query or url.fragment:
                    raise ValueError("unexpected URL")
        validate = getattr(catalog, "directory_url_matches", None)
        if validate and not validate(link, query.market, query.area):
            raise ValueError("wrong directory location")
        ident = catalog.restaurant_id(link)
        rating, reviews = card["rating"], card["reviews"]
        if (not ident or link in rows or not isinstance(card["address"], str)
                or rating is not None and (type(rating) not in (float, int) or not 0 < rating <= 5)
                or reviews is not None and (type(reviews) is not int or reviews < 0)):
            raise ValueError("invalid listing")
        row = {k: v for k, v in card.items() if k != "listing"}
        rows[link] = dict(row, provider=name, market=query.market, id=ident,
                          area_genre=f"{query.area} / {card['cuisine']}")
    return list(rows.values())


def _supplements(source, query, catalog):
    """Each directory entry is independent. Full replacement lists remain atomic."""
    cards = source["rows"]
    if not isinstance(cards, list) or len(cards) > 80:
        raise ValueError("invalid directory size")
    valid = {}
    for card in cards:
        try:
            if (not isinstance(card, dict) or card["address"] != ""
                    or any(card[key] is not None for key in ("rating", "reviews", "photo_url"))):
                continue
            status = card.get("link_status", "verified")
            if status not in ("verified", "stale", "unconfirmed"):
                continue
            card = {k: v for k, v in card.items() if k != "link_status"}
            row, = _rows({"provider": source["provider"], "rows": [card]}, query, catalog)
            if status != "verified":
                row["link_status"] = status
            valid.setdefault(row["id"], row)
        except (TypeError, ValueError, KeyError, AttributeError):
            continue
    return list(valid.values())


def start(query, catalogs):
    """Return a bounded per-provider reader, or None when reuse is disabled."""
    base = os.getenv("TABETAI_POOL_ORIGIN", ORIGIN)
    area = _AREAS.get(query.market, {}).get((query.area or "").strip().casefold())
    names = _PROVIDERS.intersection(catalogs)
    # Production only serves area directories. Match a canonical cuisine locally.
    filtered = base == ORIGIN and bool(query.genre)
    if filtered and not known_genre(query.genre):
        return None
    if (not re.fullmatch(r"https://[a-z0-9-]+[.]throbbing-morning-8c2b[.]workers[.]dev", base)
            or os.getenv("TABETAI_NO_CACHE") == "1" or not area or not names
            or query.locale not in ("tw", "en", "cn", "kr", "th")
            or query.dish or query.keyword
            or (not filtered and query.genre not in (None, "", "sushi"))
            or query.people or query.spend or query.vacancy_date or query.vacancy_time
            or query.limit != 20 or query.pages != 1 or query.start_page != 1):
        return None
    category = "all" if filtered else query.genre or "all"
    path = f"/v2/pool/{query.market}/{area}/{category}/{query.locale}"
    ready, hits, extras = Event(), {}, {}
    end = time.monotonic() + 0.4

    def load():
        try:
            request = Request(base + path, headers={"X-Directory-Limit": "80", "Cache-Control": "no-cache", "User-Agent": "Tabetai/2.1"})
            with urlopen(request, timeout=1.5) as response:
                if response.status != 200 or response.geturl() != request.full_url:
                    return
                raw = response.read(_MAX + 1)
            if len(raw) > _MAX:
                return
            data = json.loads(raw)
            if data["schema"] != 1 or data["path"] != path:
                return
            seen = set()
            for source in data["sources"]:
                if not isinstance(source, dict) or not isinstance(source.get("provider"), str):
                    continue
                name = source["provider"]
                if name not in names:
                    continue
                if name in seen:
                    extras.pop(name, None)
                    hits.pop(name, None)
                    continue
                seen.add(name)
                try:
                    if (type(source["generation"]) is int and source["generation"] > 0
                            and type(source["until"]) is int and source["until"] > time.time()):
                        mode = source.get("mode", "full")
                        if mode not in ("full", "supplement") or (base == ORIGIN and mode != "supplement"):
                            continue
                        target = extras if mode == "supplement" else hits
                        parse = _supplements if mode == "supplement" else _rows
                        rows = parse(source, query, catalogs[name])
                        if filtered:
                            rows = [r for r in rows if market_genre(r["cuisine"], query.market) == query.genre]
                        if rows:
                            target[name] = (rows, source["generation"], source["until"])
                except (TypeError, ValueError, KeyError, AttributeError):
                    continue
        except Exception:
            extras.clear()
            hits.clear()  # An optional read must never prevent live discovery.
        finally:
            ready.set()

    Thread(target=load, daemon=True).start()

    def read(name):
        if base == ORIGIN:
            # Production currently serves supplemental links only. Never delay live discovery.
            return None
        if name in names and ready.wait(max(0, end - time.monotonic())):
            hit = hits.get(name)
            if hit and hit[2] > time.time():
                return hit
        return None

    def supplements():
        if not ready.is_set():
            return {}
        return {k: v for k, v in extras.items() if v[2] > time.time()}

    read.supplements = supplements
    return read

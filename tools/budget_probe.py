"""Read-only listing experiment. Run one market per process; persist no venue identifiers."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
from pathlib import Path
import re
import sys
import time
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.domain.market_directory import MARKET_DIRECTORY
from tabetai.domain.spend import normalize_price
from tabetai.ports.catalog import SearchQuery, page_locale
from tabetai.providers.markets import route
from tabetai.providers.registry import resolve


def read(provider, query):
    start = time.monotonic()
    try:
        catalog = resolve(provider).catalog()
        if hasattr(catalog, "listing_page"):
            rows, _ = catalog.listing_page(query, 1)
        elif hasattr(catalog, "listing"):
            rows = catalog.listing(query)
        else:
            rows, _ = catalog.search_page(query)
        rows = list(rows)[:query.limit]
        status = "ok" if rows else "empty"
    except Exception as error:
        status, rows = type(error).__name__, []
    return status, round((time.monotonic()-start)*1000), rows


def probe(market, area, ceiling):
    if ceiling is None or ceiling <= 0:
        raise ValueError("An explicit positive local budget is required for the probe")
    from tabetai.providers.adapters import opentable
    parse = opentable._parse_multi_search_restaurants
    raw_bands = {}
    def record(payload, *args, **kwargs):
        result = parse(payload, *args, **kwargs)
        search = ((payload.get("data") or {}).get("restaurantSearchV2") or {}).get("searchResults") or {}
        for item in search.get("restaurants") or ():
            if isinstance(item, dict) and isinstance(item.get("priceBand"), dict):
                band = item["priceBand"]
                key = tuple(band.get(k) for k in ("priceBandId", "currencySymbol", "name"))
                raw_bands[key] = raw_bands.get(key, 0) + 1
        return result
    opentable._parse_multi_search_restaurants = record
    providers = route(market, "discover").direct
    query = SearchQuery(market=market, area=area, meal="dinner", locale=page_locale("en", market))
    sent = []
    def count(event, args):
        if event == "http.client.send" and bytes(args[1])[:8].startswith((b"GET ", b"POST ", b"HEAD ")):
            sent.append(time.monotonic())
    sys.addaudithook(count)
    from tabetai.providers.transport import browser_http
    if browser_http._curl_requests:
        session = browser_http._curl_requests.Session
        original = session.request
        def tracked(self, *args, **kwargs):
            sent.append(time.monotonic())
            return original(self, *args, **kwargs)
        session.request = tracked
    start = time.monotonic()
    with ThreadPoolExecutor(max_workers=6) as pool:
        first = list(pool.map(lambda p: read(p, query), providers))
    elapsed = round(1000*(time.monotonic()-start))
    observations, ids, names = [], {}, {}
    def collect(source, response, extra=False):
        status, ms, rows = response
        batch = dict(source=source, status=status, ms=ms, extra=extra, rows=[])
        for row in rows:
            if row.get("market", market) != market or row.get("provider", source) != source:
                continue
            name = re.sub(r'[^\w]', '', unicodedata.normalize("NFKC", row.get("name") or "").casefold())
            if not name:
                continue
            spend = normalize_price(row, market, "dinner", source)
            geo = row.get("geo") or {}
            xy = geo.get("lat"), geo.get("lng")
            # A repeated listing never contributes twice. Cross-provider matches require location.
            key = source, row.get("id") or row.get("url") or name
            identity = ids.setdefault(key, len(ids))
            if all(isinstance(x, (int, float)) for x in xy):
                for other, point in names.get(name, []):
                    if max(abs(a-b) for a,b in zip(point,xy)) < .00025:
                        identity = ids[key] = other
                        break
                names.setdefault(name, []).append((identity, xy))
            label = spend.label.strip()
            if len(label)>60 or not re.search(r'[0-9$€£¥฿₩]', label):
                label = ""
            batch["rows"].append(dict(key=identity, kind=spend.kind, label=label,
                low=spend.low, high=spend.high, rating=row.get("rating") or row.get("source_rating"),
                reviews=row.get("reviews") or row.get("source_reviews"), category=names.setdefault(
                    ("category",row.get("cuisine") or (row.get("area_genre") or "").split(" / ")[-1]),len(names))))
        observations.append(batch)
    for provider, result in zip(providers, first):
        collect(provider, result)
    base_calls = len(sent)
    costs = {}
    def measure(label, source, action):
        before = len(sent)
        response = action()
        collect(source, response, label)
        costs[label] = len(sent)-before
        return response[2]

    def detail(row):
        start = time.monotonic()
        try:
            info = resolve("google_maps").catalog().detail(row["url"], query.locale)
            if info.get("id") != row.get("id"):
                return "unmatched", round(1000*(time.monotonic()-start)), []
            return "ok", round(1000*(time.monotonic()-start)), [info]
        except Exception as error:
            return type(error).__name__, round(1000*(time.monotonic()-start)), []

    if "google_maps" in providers and first[providers.index("google_maps")][0] == "ok":
        base = first[providers.index("google_maps")][2]
        seen = {r["id"] for r in base}
        measure("detail", "google_maps", lambda: detail(base[0]))
        if len(base) > 1:
            measure("control", "google_maps", lambda: detail(base[1]))
        extra = measure("widen", "google_maps", lambda: read("google_maps", replace(query, keyword="affordable restaurants")))
        target = next((r for r in extra if r["id"] not in seen), None)
        if target:
            measure("widen_detail", "google_maps", lambda: detail(target))
    if "opentable" in providers and len(first[providers.index("opentable")][2]) >= query.limit:
        measure("next", "opentable", lambda: read("opentable", replace(query, start_page=2)))
    return dict(market=market, currency=MARKET_DIRECTORY[market][1], ceiling=ceiling,
                bands=[[*k, n] for k,n in raw_bands.items()], costs=costs, base_ms=elapsed, base_http=base_calls, extra_http=len(sent)-base_calls, batches=observations)


if __name__ == "__main__":
    print(json.dumps(probe(sys.argv[1],sys.argv[2],float(sys.argv[3])), ensure_ascii=False))

"""Read public directory coverage without retaining responses or calling marketplaces."""
import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import median
import sys
import time
from urllib.request import Request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tabetai.domain.market_food import market_genre
from tabetai.domain.market_places import PLACES
from tabetai.providers.markets import route as market_route
from tabetai.ports.catalog import SearchQuery
from tabetai.providers import registry, shared_pool

AREAS = (("JP", "Ginza", "ginza", "tabelog"), ("TW", "Taipei", "taipei", "ifoodie"),
         ("KR", "Seoul", "seoul", "naver"), ("US", "New York", "nyc", "google_maps"))
GENRES = "sushi ramen steak italian french pizza cafe seafood".split()


def public_areas():
    for market, keys in shared_pool._PUBLIC.items():
        primary = market_route(market, "discover").direct[0]
        for key in keys:
            yield market, PLACES[market][key][0], key, primary


def measure(samples, areas=AREAS):
    times, results, sizes = [], {}, []
    for market, area, key, primary in areas:
        query = SearchQuery(area=area, market=market)
        catalogs, _ = registry.beside(primary, market=market, area=area, city=area, locale=query.locale)
        route = registry.directory_catalogs(market, primary, catalogs, registry.partners(market))
        path = f"/v2/pool/{market}/{key}/all/{query.locale}"
        request = Request(shared_pool.ORIGIN + path, headers={
            "User-Agent": "Tabetai/2.1", "Cache-Control": "no-cache", "X-Directory-Limit": "80"})
        for _ in range(samples):
            start = time.monotonic()
            with shared_pool.urlopen(request, timeout=3) as response:
                if response.geturl() != request.full_url:
                    raise ValueError("Unexpected destination")
                data = json.load(response) if response.status == 200 else {"sources": [], "path": path}
            times.append(round(1000 * (time.monotonic() - start)))
            if data["path"] != path:
                raise ValueError("Unexpected scope")
        rows = [r for source in data["sources"]
                if source.get("mode") == "supplement" and source["until"] > time.time()
                and source["provider"] in route
                for r in shared_pool._supplements(source, query, route[source["provider"]])]
        # A common branch name is counted only once. Distinct names can still share a brand.
        counts = {genre: len({r["name"].casefold() for r in rows
                              if market_genre(r["cuisine"], market) == genre}) for genre in GENRES}
        def brand(row):
            label = row["name"].casefold()
            return next((prefix for prefix in ("sushi seki", "sushi of gari", "王品牛排", "雅室牛排",
                                               "bellini caffe", "bellini pasta pasta", "mo-mo-paradise")
                         if label.startswith(prefix + " ")), label)

        brands = {genre: len({brand(r) for r in rows if market_genre(r["cuisine"], market) == genre})
                  for genre in GENRES}
        sizes.extend(counts.values())
        eligible = shared_pool._PROVIDERS.intersection(route)
        results[key] = dict(eligible=sorted(eligible), missing=sorted(eligible - {r["provider"] for r in rows}),
                            read_ms=times[-samples:], links=len(rows), labels=len({r["cuisine"] for r in rows}),
                            providers=Counter(r["provider"] for r in rows), distinct_names=counts,
                            distinct_brands=brands,
                            needs_review=sum(bool(r.get("link_status")) for r in rows))
    return dict(areas=results, median_ms=median(times), cases=len(sizes), any_hit=sum(bool(n) for n in sizes),
                five_names=sum(n >= 5 for n in sizes),
                five_brands=sum(n >= 5 for area in results.values() for n in area["distinct_brands"].values()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, choices=range(1, 6), default=3)
    parser.add_argument("--all-areas", action="store_true", help="Audit every canonical area and eligible secondary provider")
    args = parser.parse_args()
    print(json.dumps(measure(args.samples, public_areas() if args.all_areas else AREAS), indent=2))

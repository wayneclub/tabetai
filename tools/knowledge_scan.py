"""Measure public platform and city coverage without persisting restaurant responses."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.client import HTTPException
import json
import os
from pathlib import Path
import sys
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from check_platform_apis import PROBES, SORT
from daily_learning import BASE, ROOT, call
from food_market_audit import CASES
from tabetai.providers.transport import plain
from tabetai.domain.market_food import BUNDLED
from tabetai.knowledge.catalog import bundled_catalog
from tabetai.ports.catalog import SearchQuery
from tabetai.providers import registry, shared_pool
from tabetai.providers.adapters.official_site import SYSTEMS
from tabetai.providers.profiles import PROFILES
from tabetai.application.recommendation.branch_menus import titles as menu_titles
from tabetai.domain.values import full_menu_items


def platforms():
    return sorted(set(SYSTEMS) | {p.name for p in PROFILES})


def menu_summary(info, data):
    """Inventory observations, never an assertion of undisclosed restaurant menu completeness."""
    rows = []
    for field in ("menu", "lunch_menu", "drink_menu"):
        material = data.get(field) or []
        if field == "lunch_menu":
            # OpenTable includes the same lunch rows in both views. Keep rows
            # inside one source (even repeated titles at different prices).
            material = [item for item in material if item not in (data.get("menu") or [])]
        rows.extend(menu_titles({**data, "menu": material}, include_drinks=True))
    photos = len(set(v for v in (data.get("menu_photos") or []) if isinstance(v, str)))
    links = {v for v in (data.get("menu_url"), data.get("official_menu_url")) if isinstance(v, str) and v}
    for field in ("menu_links", "menu_files"):
        for value in data.get(field) or []:
            url = value.get("url") if isinstance(value, dict) else value
            if isinstance(url, str) and url:
                links.add(url)
    counts = info.get("menu_counts") or {}
    if data.get("_menu_failed"):
        state = "failed"
    elif data.get("menu_status") == "partial" and rows:
        state = "partial"
    elif rows:
        expected = [(counts.get(k), len(data.get(field) or [])) for k, field in
                    (("food", "menu"), ("lunch", "lunch_menu"), ("drink", "drink_menu"))]
        state = ("advertisedComplete" if all(isinstance(n, int) and n == observed for n, observed in expected)
                 else "observedText")
    elif data.get("menu_hints_only") or data.get("menu_source") == "popular_dishes":
        state = "hintsOnly"
    elif photos:
        state = "imageOnly"
    elif links:
        state = "linkOnly"
    else:
        state = "empty"
    records = full_menu_items(data)
    # Count observed fields, not inferred values. Nothing from these rows is
    # persisted in the Worker beyond bounded aggregate coverage.
    def priced(row):
        return any(row.get(k) not in (None, "") for k in ("price_text", "price", "price_jpy", "price_original")) or any(
            isinstance(v, dict) and v.get("price_text") for v in row.get("variations") or [])
    return rows, {"state": state, "items": len(rows), "photos": photos, "links": len(links),
                  "source_rows": len(records), "priced": sum(bool(priced(r)) for r in records),
                  "categorized": sum(bool(r.get("section") or r.get("menu")) for r in records),
                  "described": sum(bool(r.get("description") or r.get("desc") or r.get("description_original")) for r in records),
                  "noted": sum(bool(r.get("notes") or r.get("section_note") or r.get("source_tags") or r.get("dietary_labels") or r.get("source_annotations")) for r in records),
                  "variant_rows": sum(bool(r.get("variations") or r.get("variant")) for r in records)}


def sample(name, day):
    """Use a rotating public listing. Keep only known food IDs and counts."""
    if name in PROBES:
        market, area, _ = PROBES[name]
    else:
        profile = next((p for p in PROFILES if p.name == name), None)
        if not profile or "search" not in profile.commands:
            return name, (0, 0, 0), Counter()
        markets = [m for m in CASES if profile.markets is None or m in profile.markets]
        if not markets:
            return name, (0, 0, 0), Counter()
        market = markets[day % len(markets)]
        area = CASES[market][0]
    try:
        catalog = registry.resolve(name).catalog()
        if not callable(getattr(catalog, "menus", None)):
            return name, (1, 0, 0), Counter()
        if name == "sevenrooms":
            row = {"url": area}
        else:
            rows = catalog.search(SearchQuery(area=area, market=market, limit=10, sort=SORT.get(name)))
            if not rows:
                return name, (2, 0, 0), Counter()
            row = rows[day % len(rows)]
        info = catalog.detail(row["url"], "tw") or {}
        data = catalog.menus(row, "tw", info) or {}
        rows, details = menu_summary(info, data)
        items = [v.get("name_original") or v.get("name") for v in rows]
        keys = [BUNDLED.identify(title, market) for title in items]
        counts = Counter(f"{market}/{key}" for key in keys if key in BUNDLED.entities)
        return name, (3, len(items), sum(counts.values()), details), counts
    except Exception as exc:
        print(name, type(exc).__name__, flush=True)
        return name, (4, 0, 0), Counter()


def city(scope):
    request = Request(BASE + "/v3/index/" + scope, headers={"User-Agent": "Tabetai-Learn/3"})
    try:
        with urlopen(request, timeout=12) as response:
            body = json.load(response)
        if body["schema"] != 3 or body["market"] + "/" + body["area"] != scope:
            raise ValueError("wrong scope")
        rows = body["branches"]
        if not isinstance(rows, list) or any(
            not isinstance(row, dict) or not isinstance(row.get("links"), list)
            or any(not isinstance(link, dict) or not isinstance(link.get("provider"), str)
                   for link in row["links"]) for row in rows
        ):
            raise ValueError("invalid branches")
        return scope, rows
    except (OSError, HTTPException, ValueError, TypeError, KeyError, AttributeError) as exc:
        print(scope, type(exc).__name__, flush=True)
        # An unavailable area is unknown, not an observed empty directory.
        return scope, None


def booking_signals(day, fetch=plain.fetch):
    """Check every booking adapter against a rotating set of reviewed public origins."""
    from html import unescape
    origins = sorted({r["origin"] for r in json.loads((ROOT / "infra/pool/sources.json").read_text())})
    found = Counter()
    for i in range(min(6, len(origins))):
        origin = origins[(day * 6 + i) % len(origins)]
        try:
            page = unescape(fetch(origin, timeout=4, same_host=True)[:1000000]).replace("\\/", "/")
        except (OSError, ValueError):
            continue
        for name, (pattern, _) in SYSTEMS.items():
            if pattern.search(page):
                found[name] += 1
    return found


def scan():
    # Providers run in a subprocess without any Worker credential.
    names = platforms()
    counts, foods, areas = Counter(), Counter(), {}
    day = datetime.now(timezone.utc).date().toordinal()
    with ThreadPoolExecutor(4) as pool:
        scopes = [f"{m}/{a}" for m, keys in shared_pool._PUBLIC.items() for a in keys]
        for scope, rows in pool.map(city, scopes):
            if rows is None:
                continue
            links = [link["provider"] for row in rows for link in row["links"]]
            counts.update(links)
            areas[scope] = [len(rows), len(set(links))]
        bookings = pool.submit(booking_signals, day)
        stats, menu_details = {}, {}
        for name, values, observed in pool.map(lambda n: sample(n, day), names):
            stats[name] = [int(name in SYSTEMS), counts[name], *values[:3]]
            menu_details[name] = values[3] if len(values) > 3 else {
                "state": {0: "linkOnly", 1: "noReader", 2: "emptySearch", 4: "failed"}.get(values[0], "empty"),
                "items": values[1], "photos": 0, "links": 0}
            foods.update(observed)
            print(name, stats[name], flush=True)
    for name, n in bookings.result().items():
        stats[name][0] += n
    return {"areas": areas, "platforms": stats, "foods": {k: [v] for k, v in foods.items()}, "menuDetails": menu_details}


SCAN_CONTRACT = 1
# These are completed coverage observations, not proof of complete menus.
# A partial or failed reader must remain eligible for a real retry.
OBSERVED = {"advertisedComplete", "observedText", "imageOnly", "linkOnly", "hintsOnly",
            "empty", "noReader", "emptySearch"}


def already_complete(body, day, semantic):
    """Skip only an exact same-day, same-release, complete coverage scan."""
    if not isinstance(body, dict) or body.get("schema") != 3:
        return False
    release, record = body.get("foodRelease"), body.get("scan")
    if (not isinstance(release, dict) or release.get("semantic_sha256") != semantic
            or not isinstance(record, dict) or record.get("day") != day
            or type(record.get("scanContract")) is not int or record["scanContract"] != SCAN_CONTRACT
            or record.get("semantic_sha256") != semantic):
        return False
    names = set(platforms())
    scopes = {f"{m}/{a}" for m, keys in shared_pool._PUBLIC.items() for a in keys}
    stats, areas, details, foods = (record.get(k) for k in ("platforms", "areas", "menuDetails", "foods"))
    if (not all(isinstance(x, dict) for x in (stats, areas, details, foods))
            or set(stats) != names or set(details) != names or set(areas) != scopes):
        return False
    def counts(values, width):
        return isinstance(values, list) and len(values) == width and all(
            type(v) is int and 0 <= v <= 100000 for v in values)
    if not all(counts(v, 2) for v in areas.values()) or not all(counts(v, 1) for v in foods.values()):
        return False
    for name in names:
        row, detail = stats[name], details[name]
        if (not counts(row, 5) or row[2] not in (0, 1, 2, 3) or row[4] > row[3]
                or not isinstance(detail, dict) or not isinstance(detail.get("state"), str)
                or detail["state"] not in OBSERVED
                or not counts([detail.get(k) for k in ("items", "photos", "links")], 3)
                or detail["items"] != row[3]):
            return False
    return True


def current_scan(day, semantic):
    """Read a bounded public aggregate, never a branch or title payload."""
    url = BASE + "/v3/knowledge"
    try:
        with urlopen(Request(url, headers={"User-Agent": "Tabetai-Learn/3"}), timeout=12) as response:
            if response.geturl() != url or response.status != 200:
                return False
            data = response.read(128 * 1024 + 1)
        return len(data) <= 128 * 1024 and already_complete(json.loads(data), day, semantic)
    except (OSError, HTTPException, ValueError, TypeError, AttributeError):
        return False


def run():
    import subprocess
    import tempfile
    day = datetime.now(timezone.utc).date().isoformat()
    semantic = bundled_catalog().semantic_sha256
    if current_scan(day, semantic):
        print("Complete current coverage scan already recorded; no duplicate provider reads", flush=True)
        return
    with tempfile.TemporaryDirectory() as folder:
        output = Path(folder) / "coverage.json"
        env = {k: v for k, v in os.environ.items() if k != "LEARN_KEY"}
        env["TABETAI_CACHE_DIR"] = folder
        subprocess.run([sys.executable, __file__, str(output)], env=env, timeout=600, check=True)
        body = json.loads(output.read_text())
        body.update(scanContract=SCAN_CONTRACT, semantic_sha256=semantic)
        print(call("/v3/scan", body))


if __name__ == "__main__":
    if sys.argv[1:]:
        Path(sys.argv[1]).write_text(json.dumps(scan()))
    else:
        run()

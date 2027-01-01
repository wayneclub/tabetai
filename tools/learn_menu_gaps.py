"""Recheck public branch menus for missing titles in the daily top-five panel."""
from collections import Counter
from datetime import datetime, timezone
import json
import re
from urllib.parse import urlsplit

from daily_learning import BASE, ROOT, call, panel
from urllib.request import urlopen
from tabetai.providers import registry
from tabetai.ports.catalog import SearchQuery
from tabetai.domain import food_trends, market_trends
from tabetai.domain.market_food import BUNDLED
from tabetai.domain.menu_release import apply, eligible
from tabetai.application.recommendation.branch_menus import titles as verified_titles
from tabetai.providers import food_trend_feed
from tabetai.providers.adapters import kakao, google_maps
from tabetai.providers.clients import naver, google_places
from tabetai.providers.official_menu import read_site
from tabetai.providers.transport.cooldown import refusal

LIMIT = 40


def graph_index():
    from tabetai.domain.knowledge_graph import KnowledgeGraph
    from food_authoring_registry import load_authoring
    from sync_food_names import compile_names

    inputs = load_authoring(ROOT)
    graph = json.loads(inputs.topology_path.read_text(encoding="utf-8"))
    names = compile_names(ROOT, inputs=inputs)["entities"]
    if inputs.crosswalk["status"] != "approved":
        raise ValueError("Food ID crosswalk is not approved")
    # Learning still uses the packaged search vocabulary for subsequent
    # ranking, so refuse to run any live scan with stale generated identities.
    if (inputs.core["revision"] != BUNDLED.revision or inputs.core["entities"] != BUNDLED.entities
            or inputs.core["markets"] != BUNDLED.markets):
        raise ValueError("Generated core is stale; run food_knowledge.py sync --write")
    return KnowledgeGraph(BUNDLED, names, graph, inputs.profiles, inputs.crosswalk["foods"])


def priorities(today):
    graph = graph_index()
    weights, unresolved, trends = Counter(), [], []
    for node, (name, entity) in graph.links.items():
        if not node.startswith("dish:"):
            continue
        if entity:
            weights[entity] += len(graph.neighbors[node])
        else:
            unresolved.append(node)
    hot = set()
    try:
        with urlopen(BASE + "/v3/knowledge", timeout=4) as response:
            scan = json.load(response).get("scan") or {}
        if 0 <= (today - datetime.fromisoformat(scan["day"]).date()).days < 7:
            for name in scan["foods"]:
                market, key = name.split("/")
                if key in BUNDLED.entities:
                    weights[key] += 1
    except (OSError, KeyError, ValueError, TypeError, AttributeError):
        pass
    for market in ("JP", "TW", "US", "KR"):
        feed = food_trend_feed.read(market)
        if market == "JP":
            rows = food_trends.latest([food_trends.bundled(), feed], today)
        else:
            rows = market_trends.latest(market, [market_trends.bundled(market), feed], today)
        for row in rows:
            key = graph.resolve(row["dish"], market)["entity"]
            if key in BUNDLED.entities:
                hot.add((market, key))
            else:
                trends.append([market, row["dish"]])
    return weights, hot, {"unmapped_dishes": unresolved, "unmapped_trends": trends,
                          "nodes": len(graph.nodes), "edges": len(graph.edges), "terms": len(graph.names),
                          "recipes": len(graph.recipes), "revision": BUNDLED.revision,
                          "lexical_links": sum(bool(n) for n, _ in graph.links.values()),
                          "mapped_ids": len(weights), "mapped_trends": len(hot)}


def targets(report, active, weights, hot):
    scores = Counter()
    for label, row in report["quality"].items():
        market, term, _ = label.split("/")
        food = BUNDLED.identify(term, market)
        for branch in row.get("branches", []):
            if branch.get("title") or branch.get("protected"):
                continue
            key = branch["branch"] + "/" + term
            scores[key] += 6 - branch["rank"] + min(weights[food], 3) + 3 * ((market, food) in hot)
    for key, item in active.items():
        scores[key] += 20 if item["day"] < report["day"] else 0
    ranked = {}
    for key, _ in scores.most_common():
        branch, term = key.rsplit("/", 1)
        market, provider, ident = branch.split("/")
        if provider not in registry.names() or report["providers"].get(provider) != "ok":
            continue
        if provider in ("naver", "kakao") and not (market == "KR" and ident.isdecimal()):
            continue
        ranked.setdefault(branch, set()).add(term)
    # Reserve half the branch budget for the four priority markets, round-robin
    # by each market’s strongest gaps. Keep existing scores within each market.
    priority = ("JP", "US", "KR", "TW")
    queues = {m: iter([b for b in ranked if b.startswith(m + "/")]) for m in priority}
    selected = {}
    reserve = min(LIMIT, max(len(priority), LIMIT // 2))
    while len(selected) < reserve:
        before = len(selected)
        for market in priority:
            branch = next(queues[market], None)
            if branch is not None:
                selected[branch] = ranked[branch]
            if len(selected) == reserve:
                break
        if len(selected) == before:
            break
    for branch, terms in ranked.items():
        if len(selected) == LIMIT:
            break
        selected.setdefault(branch, terms)
    return selected


def reread(catalog, market, ident, area, term):
    """Accept a restaurant only after its catalog and the canonical URL agree."""
    rows = catalog.search(SearchQuery(market=market, area=area, keyword=term, limit=10))
    for row in rows:
        if str(row.get("id")) != ident or not row.get("url") or str(catalog.restaurant_id(row["url"])) != ident:
            continue
        detail = catalog.detail(row["url"], "tw") or {}
        if not detail.get("name") or str(detail.get("id") or ident) != ident:
            return []
        if detail.get("url") and str(catalog.restaurant_id(detail["url"])) != ident:
            return []
        return catalog.menus(row, "tw", detail) or {}
    return []


def read_menus(selected):
    """Group Naver IDs and stop reading a provider on a refusal."""
    blocked = set()
    areas = {(market, case[1]): case[0] for _, (market, _, case) in panel()}
    catalogs = {}
    ids = [k.split("/")[2] for k in selected if k.startswith("KR/naver/")]
    for pos in range(0, len(ids), 5):
        try:
            pages = naver.restaurants(ids[pos:pos+5], locale="tw")
        except (OSError, ValueError) as error:
            if refusal(error)[0]:
                break
            continue
        for ident in ids[pos:pos+5]:
            page = pages.get(ident) or {}
            if str((page.get("base") or {}).get("id")) == ident:
                yield "KR/naver/" + ident, {"menu": (page.get("placeMenus") or {}).get("items") or []}
    for branch in selected:
        market, provider, ident = branch.split("/")
        if provider in blocked or provider == "naver":
            continue
        try:
            if provider == "kakao":
                items = kakao.KakaoCatalog().menus({"id": ident})
            elif provider != "google_maps":
                if provider not in catalogs:
                    catalogs[provider] = registry.resolve(provider).catalog()
                catalog = catalogs[provider]
                term = next(iter(sorted(selected[branch])))
                if not callable(getattr(catalog, "menus", None)) or (market, term) not in areas:
                    continue
                items = reread(catalog, market, ident, areas[market, term], term)
            else:
                place = google_places.place(ident, lang="en", country=market.lower())
                if not place or place.get("place_id") != ident:
                    continue
                row = google_maps._row(place)
                site = urlsplit(row.get("official_url") or "")
                if site.scheme != "https" or site.query or site.username:
                    continue
                items = read_site(row, market=market)
            yield branch, items or {}
        except (KeyError, TypeError, ValueError, OSError) as error:
            if refusal(error)[0]:
                blocked.add(provider)


def study(report, active, today, reader=read_menus):
    weights, hot, coverage = priorities(today)
    selected = targets(report, active, weights, hot)
    patterns = {(market, case[1]): case[3] for _, (market, _, case) in panel()}
    verified, missing = {}, []
    for branch, material in reader(selected):
        if branch not in selected:
            continue
        market = branch.split("/")[0]
        # Menu readers may return partial rows, link-only, photographs or hints.
        # Keep positive observations; absence from an unproven subset is not deletion.
        if not isinstance(material, dict):
            material = {"menu": material}  # legacy injected readers
        rows = []
        for field in ("menu", "lunch_menu", "drink_menu"):
            rows.extend(verified_titles({**material, "menu": material.get(field)}, include_drinks=True))
        titles = [item[field] for item in rows for field in ("name_original", "name") if field in item]
        for term in selected[branch]:
            key = branch + "/" + term
            if (market, term) not in patterns:
                continue
            title = next((t for t in titles if eligible(market, term, t)
                          and re.search(patterns[market, term], t, re.I)), None)
            if title:
                verified[key] = title
    # Replay the exact Muse evidence rule on the same branches before submitting.
    preview = {**active, **{key: {"title": title, "day": report["day"]} for key, title in verified.items()}}
    for key in missing:
        preview.pop(key, None)
    paired = {}
    for label, row in report["quality"].items():
        if row.get("error"):
            continue
        market, term, _ = label.split("/")
        def count(entries):
            rows = []
            seen = set()
            for branch in row.get("branches", []):
                if branch.get("title") or branch.get("protected") or branch["branch"] in seen:
                    continue
                seen.add(branch["branch"])
                _, platform, ident = branch["branch"].split("/")
                rows.append({"provider": platform, "id": ident, "url": "https://example.org/" + ident})
            apply(rows, market, term, entries, today)
            return row["menu_titles"] + sum("food_match" in r for r in rows)
        paired[label] = [count(active), count(preview)]
    return {"day": report["day"], "verified": verified, "missing": missing, "paired": paired,
            "reads": len(selected), "coverage": coverage}


def run():
    # The installed Worker may still be on the previous title-feed version.
    # Do not fetch its historical branch payload or recrawl marketplace
    # menus before a source-specific retention/display grant is verified.
    print(json.dumps({"status": "withheld_rights", "reads": 0}))


if __name__ == "__main__":
    run()

"""Recheck public branch menus for missing titles in the daily top-five panel."""
from collections import Counter
from datetime import datetime, timezone
import json
import re
from urllib.parse import urlsplit

from daily_learning import ROOT, call, panel
from tabetai.domain import food_trends, market_trends
from tabetai.domain.market_food import BUNDLED
from tabetai.domain.menu_release import apply, eligible
from tabetai.providers import food_trend_feed
from tabetai.providers.adapters import kakao, google_maps
from tabetai.providers.clients import naver, google_places
from tabetai.providers.official_menu import read_site
from tabetai.providers.transport.cooldown import refusal

LIMIT = 40


def graph_index():
    from tabetai.domain.knowledge_graph import KnowledgeGraph
    folder = ROOT / "src/tabetai/knowledge"
    graph = json.loads((ROOT / "integrations/muse/FOOD-TOPOLOGY.json").read_text())
    names = json.loads((folder / "food_names.json").read_text())["entities"]
    recipes = json.loads((folder / "regional-profiles.json").read_text())
    return KnowledgeGraph(BUNDLED, names, graph, recipes)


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
    selected = {}
    for key, _ in scores.most_common():
        branch, term = key.rsplit("/", 1)
        market, provider, ident = branch.split("/")
        if provider not in ("naver", "kakao", "google_maps") or report["providers"].get(provider) != "ok":
            continue
        if provider in ("naver", "kakao") and not (market == "KR" and ident.isdecimal()):
            continue
        if branch in selected or len(selected) < LIMIT:
            selected.setdefault(branch, set()).add(term)
    return selected


def read_menus(selected):
    """Group Naver IDs and stop reading a provider on a refusal."""
    blocked = set()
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
                yield "KR/naver/" + ident, (page.get("placeMenus") or {}).get("items") or []
    for branch in selected:
        market, provider, ident = branch.split("/")
        if provider in blocked or provider == "naver":
            continue
        try:
            if provider == "kakao":
                items = kakao.KakaoCatalog().menus({"id": ident}).get("menu")
            else:
                place = google_places.place(ident, lang="en", country=market.lower())
                if not place or place.get("place_id") != ident:
                    continue
                row = google_maps._row(place)
                site = urlsplit(row.get("official_url") or "")
                if site.scheme != "https" or site.query or site.username:
                    continue
                items = read_site(row, market=market).get("menu")
            yield branch, items or []
        except (KeyError, TypeError, ValueError, OSError) as error:
            if refusal(error)[0]:
                blocked.add(provider)


def study(report, active, today, reader=read_menus):
    weights, hot, coverage = priorities(today)
    selected = targets(report, active, weights, hot)
    patterns = {(market, case[1]): case[3] for _, (market, _, case) in panel()}
    verified, missing = {}, []
    for branch, items in reader(selected):
        market = branch.split("/")[0]
        titles = [item["name"] for item in items if isinstance(item, dict) and isinstance(item.get("name"), str)
                  and item.get("source") not in ("review", "dish_hint", "delivery", "pickup")]
        for term in selected[branch]:
            key = branch + "/" + term
            if (market, term) not in patterns:
                continue
            title = next((t for t in titles if eligible(market, term, t)
                          and re.search(patterns[market, term], t, re.I)), None)
            if title:
                verified[key] = title
            elif titles and key in active:
                missing.append(key)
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
    job = call("/study", {})
    if not job.get("report"):
        return
    result = study(job["report"], job["active"], datetime.now(timezone.utc).date())
    print(json.dumps(call("/evaluate", {**result, "revision": job["revision"]}), ensure_ascii=False))


if __name__ == "__main__":
    run()

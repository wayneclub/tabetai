"""Project query knowledge separately from evidence for an individual restaurant."""
from contextvars import ContextVar
import os

from tabetai.domain.market_food import BUNDLED
from tabetai.domain.regional_profiles import profile

current_index = ContextVar("area_index", default=None)


def annotate(result, options):
    if os.getenv("TABETAI_V3") == "0":
        return
    rows = result.get("restaurants") or result.get("results") or []
    if not rows:
        return
    market = getattr(options, "market", None)
    terms = [getattr(options, k, None) for k in ("keyword", "genre")]
    dish = getattr(options, "dish", ()) or ()
    terms.extend([dish] if isinstance(dish, str) else dish)
    ids = {BUNDLED.route_query(word, market) for word in terms if isinstance(word, str) and word}
    if len(ids) == 1:
        key = next(iter(ids))
        if key in BUNDLED.entities:
            result["food_knowledge"] = {"id": key, "labels": BUNDLED.entities[key]["labels"], **profile(key)}
    scope = current_index.get() or {}
    links = scope.get("links", {}) if scope.get("owner") is options else {}
    for row in rows:
        provider = row.get("provider") or result.get("provider")
        key = (provider, row.get("url"))
        if key in links and not row.get("link_status"):
            branch, pairs = links[key]
            if branch.startswith(f"{market}/"):
                row["branch_id"] = branch
                row["verified_links"] = [{"provider": p, "url": url} for p, url in pairs]

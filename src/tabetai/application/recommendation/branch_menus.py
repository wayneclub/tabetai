"""Reuse a menu only for the same Maps branch and current accepted source URL."""
import hashlib
import json
import os
from pathlib import Path
import time
from urllib.parse import urlsplit

from tabetai.domain.market_food import drinks_only, listing_matcher, menu_evidence
from tabetai.domain.platforms import MAP_SOURCE, facts
from tabetai.storage.private_file import save

TTL = 86400


def titles(page, *, include_drinks=False):
    """Only actual menu rows. Other channels, estimates and reviews stay separate."""
    if (page.get("_menu_failed") or page.get("_enrich_failed") or page.get("menu_hints_only")
            or page.get("menu_source") == "popular_dishes"):
        return []
    result = []
    for item in page.get("menu") if isinstance(page.get("menu"), list) else ():
        if not isinstance(item, dict) or item.get("source") in ("delivery", "pickup", "review", "dish_hint", "option"):
            continue
        fields = {k: v.strip() for k in ("name", "name_original", "section")
                  if isinstance(v := item.get(k), str) and 0 < len(v.strip()) <= 180}
        if fields.get("name") or fields.get("name_original"):
            result.append(fields)
        if len(result) == 500:
            break
    return result if include_drinks or not drinks_only(result) else []


def path_for(row, market, source, url, locale):
    if (os.environ.get("TABETAI_NO_CACHE") == "1" or not market or not url
            or not all(row.get(k) for k in ("id", "name", "address"))):
        return None
    token = json.dumps([market, row["id"], row["name"], row["address"], source, url, locale])
    return Path(os.environ.get("TABETAI_CACHE_DIR") or os.path.expanduser("~/.cache/tabetai"),
                "branch-menu-v1", hashlib.sha256(token.encode()).hexdigest())


def cached(path):
    if not path:
        return {}
    try:
        with path.open("rb") as stream:
            data = json.loads(stream.read(1048576))
        if isinstance(data, dict) and 0 <= time.time() - data["at"] < TTL:
            return data
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        pass
    return {}


def accepted(row, pages):
    links = {(x.get("provider"), x.get("url")) for x in row.get("also_on") or ()}
    for page in pages:
        provider, url = page.get("provider"), page.get("url")
        if (provider and provider != MAP_SOURCE and url and (provider, url) in links
                and not page.get("link_status") and not page.get("_enrich_failed")):
            yield provider, url, page


def _same_host(site, link):
    try:
        target = urlsplit(link)
        return (target.scheme == "https" and target.hostname and not target.username
                and target.port in (None, 443) and target.hostname == urlsplit(site).hostname)
    except (TypeError, ValueError, AttributeError):
        return False


def supplement(row, info, pages, market, locale, dish, reader=None):
    """One optional cold read via reader. Preserve the existing menu, prices and order."""
    if row.get("provider") != MAP_SOURCE or row.get("link_status") or info.get("link_status") or info.get("_enrich_failed"):
        return False
    match = listing_matcher(dish, market, for_menu=True)
    if not match:
        return False
    current = menu_evidence(match, info, sections=True) or {}
    if row.get("food_match") and current.get("basis") in (None, "section"):
        current = row["food_match"]
    if current.get("basis") in ("menu", "item"):
        return False
    sources = list(accepted(row, pages))
    site = row.get("official_url")
    if site and row.get("address") and row.get("id"):
        sources.append(("official", site, {}))
    pending = []

    def use(provider, url, items):
        if not items:
            return False
        evidence = menu_evidence(match, {"menu": items, "menu_provider": provider}, sections=True)
        if evidence and (evidence["basis"] == "menu" or not current):
            info["_branch_match"] = dict(evidence, source=url)
            return True
        return False

    for provider, url, page in sources:
        path = path_for(row, market, provider, url, locale)
        items = titles(page, include_drinks=True)
        saved = cached(path)
        if items and path and items != saved.get("menu"):
            try:
                save(path, {"at": time.time(), "menu": items}, durable=False)
            except OSError:
                pass
        link = saved.get("link") if provider == "official" else None
        if link and _same_host(url, link):
            if not info.get("official_menu_url"):
                info["official_menu_url"] = link
        else:
            link = None
        if use(provider, link or url, items or titles(saved, include_drinks=True)):
            return False
        if not items and not saved and (provider == "official" or facts(provider).branch_menu_read):
            pending.append((provider, url, page, path))
    if not reader or not pending:
        return False
    provider, url, page, path = pending[0]
    try:
        material = reader(provider, page)
        if (not isinstance(material, dict) or material.get("provider") not in (None, provider)
                or material.get("url") not in (None, url)
                or (page.get("id") and material.get("id") and str(page["id"]) != str(material["id"]))):
            return True
        items = titles(material, include_drinks=True)
        link = material.get("official_menu_url")
        if provider != "official":
            link = None
        if link and not _same_host(url, link):
            return True
        if link:
            if not info.get("official_menu_url"):
                info["official_menu_url"] = link
        use(provider, link or url, items)
        if (items or link) and path:
            save(path, {"at": time.time(), "menu": items, "link": link}, durable=False)
    except Exception:
        # Optional catalog failures leave the primary evidence unchanged.
        pass
    return True

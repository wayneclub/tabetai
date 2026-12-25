"""Find one restaurant the user names on every platform, however it is rated."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

from tabetai.application.integration.combined import _state
from tabetai.domain.venue import similar_name
from tabetai.ports.catalog import SearchQuery
from tabetai.storage.food_index import japanese_form

SHOWN = 5  # of one platform
POSSIBLE = 3
_FIELDS = ("name", "url", "area_genre", "rating", "reviews", "source_rating", "address", "budget_lunch", "budget_dinner")


def find(name, area, catalogs, *, states=None, wider=None, locale="tw"):
    """Places of this name by platform, and what each platform answered.

    `wider` is the prefecture: a shop is often filed under the next district. A platform that
    could not be asked proves nothing, so the answer names it."""
    query = SearchQuery(area=area, keyword=japanese_form(name), locale=locale, limit=10)
    asks = [(provider, catalog, query) for provider, catalog in catalogs.items()]
    if wider and wider != area and "tabelog" in catalogs:
        asks.append(("tabelog", catalogs["tabelog"], replace(query, area=wider)))

    def ask(job):
        _, catalog, wanted = job
        try:
            return catalog.search(wanted), "ok"
        except (OSError, RuntimeError, ValueError) as error:
            state = _state(error)
            return [], "needs_area" if state == "no_area" and not area else state

    with ThreadPoolExecutor(max_workers=max(1, len(asks))) as pool:
        answers = list(pool.map(ask, asks))
    places, possible, seen, sources = [], [], set(), dict(states or {})
    for (provider, catalog, wanted), (rows, state) in zip(asks, answers):
        if sources.get(provider, "ok") == "ok":
            sources[provider] = state
        shown = 0
        for row in rows:
            if row["url"] in seen:
                continue
            seen.add(row["url"])
            sure = any(similar_name(row.get("name"), text) for text in (name, query.keyword))
            # Some sites answer an unknown word with unrelated places. Others match it but print a translated name.
            if not sure and not getattr(catalog, "search_matches_names", False):
                continue
            place = {"provider": provider, **{key: row[key] for key in _FIELDS if row.get(key) not in (None, "")}}
            if wanted.area != area:
                place["outside_area"] = True
            elif area and getattr(catalog, "names_anywhere", False):
                place["area_unchecked"] = True
            if not sure:
                possible.append(place)
            elif shown < SHOWN:
                shown += 1
                places.append(place)
    result = {"name": name, "area": area, "found": bool(places), "places": places,
              "possible": possible[:POSSIBLE], "sources": sources}
    if not places:
        silent = [provider for provider, state in sources.items() if state not in ("ok", "no_area")]
        result["next_step"] = (
            "Check `possible` first: a site may print the name in another language. " if possible else "") + (
            f"Not checked: {', '.join(silent)}. " if silent else "") + (
            "Now look for it on the web.")
    return result

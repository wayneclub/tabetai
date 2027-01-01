"""What a platform with a plain restaurant list does the same way: page, filter, order, then read one place.

An adapter supplies the request and the row. Adapters with a workflow of their own use only the parts that fit."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from tabetai.domain.values import eligible_photo
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.clients.listing import passes_rating

BY_RATING = frozenset({"rating", "highest_rated", "score"})
BY_REVIEWS = frozenset({"reviews", "review_count", "popular"})

Row = dict[str, Any]


def order(query: SearchQuery) -> str:
    return (query.sort or "").strip().lower()


def limit(query: SearchQuery) -> int:
    return max(1, int(query.limit or 10))


def collect(
    query: SearchQuery,
    texts: Iterable[str | None],
    fetch: Callable[[str | None, int], list[Row]],
    normalize: Callable[[Row], Row | None],
    *,
    page_size: int,
    pages: int,
) -> list[Row]:
    """Read up to `pages` pages for each text until there are enough rows. A place counts once.

    `fetch(text, page)` counts pages from 1. `normalize` returns None for a place to leave out.
    An asked order reads three times the limit, so that the best of them can lead."""
    want = limit(query) * (3 if order(query) in BY_RATING | BY_REVIEWS else 1)
    first = max(1, int(query.start_page or 1))
    rows: list[Row] = []
    seen: set[str] = set()
    for text in texts:
        for page in range(first, first + pages):
            batch = fetch(text, page)
            for item in batch:
                row = normalize(item)
                if not row or not row.get("name") or not row.get("url"):
                    continue
                key = row.get("id") or row["url"]
                if key in seen or not passes_rating(row, query.min_rating):
                    continue
                seen.add(key)
                rows.append(row)
            if len(batch) < page_size or len(rows) >= want:
                break
        if len(rows) >= want:
            break
    return rows


def ranked(rows: list[Row], query: SearchQuery) -> list[Row]:
    """In the asked order, an unrated place last. Without one, as the platform listed them."""
    if order(query) in BY_RATING:
        return sorted(rows, reverse=True, key=lambda row: (
            row.get("rating") is not None, row.get("rating") or 0, row.get("reviews") or 0))
    if order(query) in BY_REVIEWS:
        return sorted(rows, reverse=True, key=lambda row: (row.get("reviews") or 0, row.get("rating") or 0))
    return rows


def genre_mark(query: SearchQuery) -> Row:
    """The list was asked for the cuisine itself, so each row serves it."""
    return {"genre_listed": True} if query.genre and not query.keyword else {}


def target_of(venue: Row, *keys: str) -> Any:
    """The first way this venue can be looked up."""
    for key in keys:
        if venue.get(key):
            return venue[key]
    names = " or ".join(keys) if len(keys) < 3 else f"{', '.join(keys[:-1])}, or {keys[-1]}"
    raise ValueError(f"venue must include {names}")


def with_gallery(catalog, info: Row, locale: str, wanted: bool) -> Row:
    """The place page, and every photo when the caller wants the gallery."""
    if wanted:
        info["photos"] = catalog.gallery(info, locale).get("photos", [])
    return info


def shop_photos(info: Row) -> list[str]:
    """Up to five photos that the restaurant put on its page: the place itself, then one of each dish."""
    dishes, boards = info.get("dish_photos") or [], info.get("menu_photos") or []
    own = [url for url in info.get("photos") or [] if url not in boards]
    return list(dict.fromkeys(url for url in (*own, *dishes) if eligible_photo(url)))[:5]


def known_menu(info: Any, *more: str) -> Row | None:
    """The menu a place page already carried, so that it is not read twice."""
    if not isinstance(info, dict) or info.get("menu") is None:
        return None
    return {
        "dishes": info.get("dishes") or info["menu"] or [],
        "menu": info["menu"] or [],
        **{key: info.get(key) or [] for key in more},
        "menu_photos": info.get("menu_photos") or [],
        **{key: info[key] for key in ("menu_scope","menu_source","menu_hints_only","menu_url","official_menu_url","menu_provider","menu_links","menu_files", "menu_board_urls","supplemental_menu","lunch_menu","drink_menu","_menu_failed",
                                     "menu_asset_sources","menu_asset_schedule","menu_checked_at",
                                     "menu_current_assets","menu_current_checked_at","menu_assets_partial","menu_book_metadata") if key in info},
        "menu_status": info.get("menu_status") or ("loaded" if info["menu"] else "image_only" if info.get("menu_photos") or info.get("menu_board_urls") else "link_only" if info.get("menu_url") or info.get("menu_links") or info.get("menu_files") else "unavailable"),
    }

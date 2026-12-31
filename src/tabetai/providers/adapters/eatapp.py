"""Read-only Eat App adapter backed by ``eatapp.co``.

Supports:
- ``search`` / ``recommend`` across Dubai and Abu Dhabi (plus other regions) with
  server-side keyword search, cuisine/neighborhood pages, pagination, and
  client-side filtering/sorting (rating, reviews, price tier, deals, name, limit).
- ``detail`` / ``card`` / ``gallery`` with JSON-LD metadata, coordinates,
  opening hours, high-resolution gallery photos, menu links, and experiences.
- ``vacancy`` / ``booking_check`` via pure-HTTP ``/reserve/<slug>`` live slot parsing.
- Multi-language support: ``en`` / ``ar`` for directory pages and 12 native
  locales on ``/reserve/`` (``en``, ``ar``, ``fr``, ``es``, ``de``, ``ja``,
  ``ko``, ``zh``, ``it``, ``nl``, ``tr``, ``vi``).

Never submits, modifies, or cancels reservations.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from tabetai.providers.adapters import day_times, list_workflow
from tabetai.providers.adapters.review_list import ReviewList
from tabetai.providers.clients import eatapp as client


_DINING_STYLES = frozenset({"fine dining", "casual dining", "bar", "cafe", "lounge", "fast casual", "bistro"})


def restaurant_id(value: str | None) -> str | None:
    """Return the Eat App slug extracted from ``value``."""
    return client.slug_of(value)


def booking_link(value: str | None, locale: str = "en") -> str | None:
    """Return the canonical HTTPS Eat App reserve URL."""
    slug = client.slug_of(value)
    return client.reserve_url(slug, locale=locale) if slug else None


class EatAppCatalog(ReviewList):
    """Read-only Eat App catalog implementation."""

    accepts_preferences = True
    detail_has_photos = True
    search_shows_times = False

    def __init__(self, eatapp_client: client.EatAppClient | None = None):
        self._client = eatapp_client or client.EatAppClient()
        self._photos_cache: dict[str, list[str]] = {}
        self._detail_cache: dict[str, dict[str, Any]] = {}

    def restaurant_id(self, value: str | None) -> str | None:
        return client.slug_of(value)

    def booking_link(self, value: str | None, locale: str = "en") -> str | None:
        slug = client.slug_of(value)
        return client.reserve_url(slug, locale=locale) if slug else None

    def supports_area(self, market: str | None, area: str | None) -> bool:
        if market and market.upper() != "AE":
            return False
        if not area:
            return True
        low = area.strip().lower()
        return bool(
            low in client.REGION_PARAMS
            or any(k in low for k in client.REGION_PARAMS)
            or client.resolve_neighborhood(area)
        )

    def _fetch_page(self, query, page: int = 1, locale: str | None = None) -> tuple[list[dict[str, Any]], int, str]:
        area = getattr(query, "area", None)
        market = getattr(query, "market", None)
        keyword = getattr(query, "keyword", None)
        genre = getattr(query, "genre", None)
        loc = locale or getattr(query, "locale", None) or "en"

        region = client.resolve_region(area, market)
        cuisine_slug = client.resolve_cuisine(genre)
        neighborhood_slug = client.resolve_neighborhood(area)

        if keyword:
            html = self._client.fetch_search(region=region, keyword=keyword, page=page, locale=loc)
            fetched_by = "keyword"
        elif cuisine_slug:
            html = self._client.fetch_category(region=region, slug=cuisine_slug, page=page, locale=loc)
            fetched_by = "cuisine"
        elif neighborhood_slug:
            html = self._client.fetch_category(region=region, slug=neighborhood_slug, page=page, locale=loc)
            fetched_by = "neighborhood"
        else:
            html = self._client.fetch_search(region=region, keyword=None, page=page, locale=loc)
            fetched_by = "all"

        rows, total_pages = client.parse_directory_html(html, locale=loc)
        return rows, total_pages, fetched_by

    def listing_page(self, query, page: int = 1, locale: str | None = None) -> tuple[list[dict[str, Any]], int]:
        rows, total_pages, fetched_by = self._fetch_page(query, page=page, locale=locale)
        cuisine = getattr(query, "genre", None)
        area = getattr(query, "area", None)
        keyword = getattr(query, "keyword", None)
        min_price = getattr(query, "min_price", None)
        max_price = getattr(query, "max_price", None)
        min_rating = None if getattr(query, "default_rating", False) else getattr(query, "min_rating", None)
        sort = getattr(query, "sort", None)
        limit = getattr(query, "limit", None)
        filtered = client.filter_and_sort_rows(
            rows,
            keyword=keyword if fetched_by != "keyword" else None,
            cuisine=cuisine if fetched_by != "cuisine" else None,
            area=area if fetched_by != "neighborhood" else None,
            min_price=min_price,
            max_price=max_price,
            min_rating=min_rating,
            sort=sort,
            limit=limit,
        )
        return filtered, total_pages

    def listing(self, query, locale: str | None = None) -> list[dict[str, Any]]:
        rows, _ = self.listing_page(query, page=1, locale=locale)
        return rows

    def search(self, query) -> list[dict[str, Any]]:
        return self.listing(query)

    def search_page(self, query) -> tuple[list[dict[str, Any]], bool]:
        rows, last = self.listing_page(query, query.start_page)
        return rows, query.start_page < last

    def by_name(self, query) -> list[dict[str, Any]]:
        """Places whose name has the first two words. The site finds no name that goes on in another way."""
        rows, _, _ = self._fetch_page(replace(query, keyword=" ".join((query.keyword or "").split()[:2])), page=1, locale=query.locale)
        return rows

    def detail(self, url: str, locale: str = "en") -> dict[str, Any]:
        slug = client.slug_of(url)
        if not slug:
            raise ValueError(f"Not an Eat App restaurant URL or slug: {url!r}")
        html = self._client.fetch_detail(slug, locale=locale)
        info = client.parse_detail_html(html, slug, locale=locale)
        if info.get("hero_photo_urls"):
            self._photos_cache[slug] = list(info["hero_photo_urls"])
        self._detail_cache[slug] = info
        return info

    def menu(self, url: str, locale: str = "en") -> dict[str, Any]:
        slug = client.slug_of(url)
        if not slug:
            return {"dishes": [], "menu": [], "menu_status": "unavailable"}
        info = self._detail_cache.get(slug) or self.detail(slug, locale=locale)
        items = info.get("menu") or []
        return {
            "dishes": items,
            "menu": items,
            "menu_url": info.get("menu_url"),
            "menu_status": "loaded" if items else "unavailable",
        }

    def enrich(
        self,
        row: dict[str, Any],
        locale: str = "en",
        *,
        include_gallery: bool = True,
        menu_mode: str = "always",
        meal: str | None = None,
    ) -> dict[str, Any]:
        target = list_workflow.target_of(row, "url", "id")
        info = self.detail(str(target), locale=locale)
        merged = {**row, **{k: v for k, v in info.items() if v is not None}}
        detail_cuisine = str(info.get("cuisine") or "").strip().lower()
        row_cuisine = str(row.get("cuisine") or "").strip()
        if row_cuisine and detail_cuisine in _DINING_STYLES and row_cuisine.lower() not in _DINING_STYLES:
            merged["cuisine"] = row_cuisine
            merged["genre"] = row.get("genre") or row_cuisine
            if row.get("area_genre"):
                merged["area_genre"] = row["area_genre"]
        if include_gallery and not merged.get("hero_photo_urls"):
            merged["hero_photo_urls"] = self.gallery(merged, locale=locale)
        return merged

    def gallery(self, row: dict[str, Any], locale: str = "en") -> list[str]:
        target = list_workflow.target_of(row, "url", "id")
        slug = client.slug_of(str(target))
        if not slug:
            return []
        if slug in self._photos_cache:
            return list(self._photos_cache[slug])
        info = self.detail(slug, locale=locale)
        return list(info.get("hero_photo_urls") or [])

    def availability_slots(
        self,
        venue: dict[str, Any] | str,
        date: str,
        people: int = 2,
        locale: str = "en",
        meal: str | None = None,
    ) -> list[str]:
        target = (
            venue.get("booking_url") or venue.get("url") or venue.get("id")
            if isinstance(venue, dict)
            else str(venue)
        )
        slug = client.slug_of(str(target))
        if not slug:
            return []
        html = self._client.fetch_availability(slug, date=date, people=int(people), locale=locale)
        normalized = client.parse_availability_html(
            html,
            date=date,
            people=int(people),
            meal=meal,
            locale=locale,
        )
        return normalized["slots"]


def create_catalog(eatapp_client: client.EatAppClient | None = None) -> EatAppCatalog:
    return EatAppCatalog(eatapp_client=eatapp_client)


def booking_check(args, *, catalog: EatAppCatalog | None = None) -> dict[str, Any]:
    """Read-only availability check for ``tabetai_cli.py booking-check --provider eatapp``."""
    target = getattr(args, "url", None) or getattr(args, "restaurant_id", None)
    if not target:
        raise ValueError("booking-check requires --url or --restaurant-id for eatapp")
    date = getattr(args, "date", None)
    if not date:
        raise ValueError("booking-check requires --date (YYYY-MM-DD) for eatapp")
    people = int(getattr(args, "people", 2) or 2)
    meal = getattr(args, "meal", None)
    locale = getattr(args, "locale", "en") or "en"

    slug = client.slug_of(str(target))
    if not slug:
        return {
            "source": client.PROVIDER,
            "status": "unavailable",
            "available": False,
            "date": date,
            "people": people,
            "meal": meal,
            "slots": [],
            "booking_url": None,
            "locale": client.reserve_locale(locale),
        }

    cat = catalog or create_catalog()
    html = cat._client.fetch_availability(slug, date=date, people=people, locale=locale)
    result = client.parse_availability_html(
        html,
        date=date,
        people=people,
        meal=meal,
        locale=locale,
    )
    last = result["max_date"]
    why = "not_open_yet" if last and date > last else "sold_out" if result["times_listed"] else None
    times = [] if result["status"] == "outside_range" else result["slots"]
    return {
        "source": client.PROVIDER,
        **result,
        "slots": times,
        "slot_count": len(times),
        **day_times.listed(times, getattr(args, "time", None), why, last),
        "booking_limits": day_times.limits(last=last),
        "booking_url": client.reserve_url(slug, locale=locale),
        "guest_booking": True,
        "account_required": False,
    }

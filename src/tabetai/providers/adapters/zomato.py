"""Read-only Zomato adapter backed by ``www.zomato.com`` public webroutes.

Supports:
- ``search`` / ``recommend`` with server-side sort (``popularity_desc``,
  ``rating_desc``, ``cost_asc``, ``cost_desc``, ``distance_asc``), cuisine slug
  pages, rating / cost-for-two / feature filters, pagination, and client-side
  refinement.
- ``detail`` / ``card`` / ``gallery`` with ratings, reviews, images, menu items
  and menu board images, address, phone, coordinates, highlights, and dining
  offers.
- ``vacancy`` / ``booking_check`` via live ``GET /webroutes/book/getTimeSlots``
  (never cached).
- Multi-language support using Zomato's verified ``hrefLangInfo`` prefixes and
  ``Accept-Language`` mapping (falling back to English for unsupported locales).

Never submits, modifies, or cancels reservations.
"""

from __future__ import annotations

import datetime as dt
import json
from typing import Any
from zoneinfo import ZoneInfo

from tabetai.domain.review_integrity import audit as audit_reviews
from tabetai.providers.adapters import day_times
from tabetai.providers.adapters.review_list import ReviewList
from tabetai.providers.clients import zomato as client
from tabetai.providers.transport import reading
from tabetai.providers.transport.cooldown import optional


def review_records(data):
    """Keep profile identifiers local and exclude ambiguous zero history values."""
    reviews = (data.get("entities") or {}).get("REVIEWS") or {}
    for row in reviews.values():
        if not isinstance(row, dict):
            continue
        n = row.get("userReviewsCount")
        author = row.get("reviewUserId")
        yield dict(review_id=row.get("reviewId"), text=row.get("reviewText"),
                   author_id=str(author) if author and str(author) != "0" else None,
                   author_reviews=n if type(n) is int and n > 0 else None)


def restaurant_id(value: str | None) -> str | None:
    """Return canonical ``<city>/<slug>`` from a Zomato URL or path."""
    return client.slug_of(value)


def booking_link(value: str | None, locale: str = "en") -> str | None:
    """Return canonical HTTPS Zomato restaurant URL."""
    return client.restaurant_url(value, "info", locale=locale)


def _today_dubai() -> str:
    return dt.datetime.now(ZoneInfo(client.DEFAULT_TIMEZONE)).date().isoformat()


def _extra_filters(
    *,
    min_rating: float | None = None,
    max_price: int | None = None,
    open_now: bool = False,
) -> list[dict[str, Any]]:
    filters: list[dict[str, Any]] = []
    if min_rating is not None:
        val = float(min_rating)
        filters.append({
            "filterType": "rating_range",
            "filterValue": f"{val:.1f}-5.0",
            "isApplied": True,
            "postKey": json.dumps({"rating": [val, 5]}),
        })
    if max_price is not None:
        # Zomato filters by Cost for Two (`cft`).
        cft = int(max_price) * 2
        filters.append({
            "filterType": "cft",
            "filterValue": str(cft),
            "isApplied": True,
            "postKey": json.dumps({"cft": [cft]}),
        })
    if open_now:
        filters.append({
            "filterType": "open_now",
            "filterValue": "true",
            "isApplied": True,
            "postKey": '{"open_now":true}',
        })
    return filters


class ZomatoCatalog(ReviewList):
    """Read-only Zomato catalog implementation."""

    accepts_preferences = True
    detail_has_photos = True
    menus_apart = True
    progressive_detail = True

    def __init__(self, zomato_client: client.ZomatoClient | None = None):
        self._client = zomato_client or client.ZomatoClient()
        self._detail_cache: dict[str, dict[str, Any]] = {}
        self._photos_cache: dict[str, list[str]] = {}
        self._page_meta: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}

    def restaurant_id(self, value: str | None) -> str | None:
        return client.slug_of(value)

    def booking_link(self, value: str | None, locale: str = "en") -> str | None:
        return client.restaurant_url(value, "info", locale=locale)

    def supports_area(self, market: str | None, area: str | None) -> bool:
        if market and market.upper() != "AE":
            return False
        if not area:
            return True
        return bool(client.resolve_city_slug(area))

    def _entry_path(self, area: str | None, genre: str | None) -> str:
        city = client.resolve_city_slug(area) or "dubai"
        c_slug = client._cuisine_slug(genre) if genre else None
        if c_slug:
            return f"/{city}/restaurants/{c_slug}"
        return f"/{city}/restaurants"

    def listing_page(
        self,
        query,
        page: int = 1,
        locale: str | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        area = getattr(query, "area", None)
        keyword = getattr(query, "keyword", None)
        genre = getattr(query, "genre", None)
        sort = getattr(query, "sort", None)
        min_rating = getattr(query, "min_rating", None)
        min_price = getattr(query, "budget_min", None)
        if min_price is None:
            min_price = getattr(query, "min_price", None)
        max_price = getattr(query, "budget_max", None)
        if max_price is None:
            max_price = getattr(query, "max_price", None)
        open_now = bool(getattr(query, "going_now", False))
        limit = getattr(query, "limit", None)
        loc = locale or getattr(query, "locale", None) or "en"

        entry = self._entry_path(area, genre)
        state_key = f"{entry}:{loc}:{keyword or ''}:{sort or ''}:{min_rating or ''}:{max_price or ''}:{int(open_now)}"
        used_cuisine_kw = False

        if page <= 1:
            rows: list[dict[str, Any]] = []
            meta: dict[str, Any] = {}
            location: dict[str, Any] = {}
            # Try cuisine slug route first when keyword is given without genre to avoid an extra full-city fetch.
            if keyword and not genre:
                kw_slug = client._cuisine_slug(keyword)
                if kw_slug:
                    kw_city = client.resolve_city_slug(area) or "dubai"
                    kw_data, kw_ok = optional(
                        lambda: self._client.get_page(f"/{kw_city}/restaurants/{kw_slug}", locale=loc, cache_s=reading.LIST_S),
                        None,
                    )
                    if kw_ok and kw_data:
                        kw_rows, kw_meta = client.parse_search_response(kw_data)
                        if kw_rows and client._applied_filters(kw_meta):
                            rows, meta = kw_rows, kw_meta
                            location = meta.get("location") or {}
                            used_cuisine_kw = True
            if not rows:
                data = self._client.get_page(entry, locale=loc, cache_s=reading.LIST_S)
                rows, meta = client.parse_search_response(data)
                location = meta.get("location") or {}
            extra = _extra_filters(min_rating=min_rating, max_price=max_price, open_now=open_now)
            # Use POST /webroutes/search/home when server-side sort or filters are requested.
            if (sort or extra) and meta.get("previousSearchParams"):
                orig_fi = meta.get("filterInfo") or {}
                server_data = self._client.search_home(
                    location,
                    meta,
                    sort=sort,
                    extra_filters=extra,
                    locale=loc,
                )
                s_rows, s_meta = client.parse_search_response(server_data)
                if s_rows:
                    rows = s_rows
                    keep_fi = s_meta.get("filterInfo") if client._applied_filters(s_meta) else orig_fi
                    meta = {**s_meta, "location": location, "filterInfo": keep_fi}
            self._page_meta[state_key] = (location, meta)
        else:
            cached = self._page_meta.get(state_key)
            if not cached:
                return [], 0
            location, prev_meta = cached
            if not prev_meta.get("hasMore"):
                return [], 0
            orig_fi = prev_meta.get("filterInfo") or {}
            extra = _extra_filters(min_rating=min_rating, max_price=max_price, open_now=open_now)
            server_data = self._client.search_home(
                location,
                prev_meta,
                sort=sort,
                extra_filters=extra,
                locale=loc,
            )
            rows, meta = client.parse_search_response(server_data)
            if not client._applied_filters(meta):
                meta = {**meta, "filterInfo": orig_fi}
            self._page_meta[state_key] = (location, meta)

        filtered = client.filter_and_sort_rows(
            rows,
            keyword=None if used_cuisine_kw else keyword,
            cuisine=None,
            min_price=min_price,
            max_price=max_price,
            min_rating=min_rating,
            sort=sort,
            limit=limit,
        )
        # Fallback to autoSuggest when keyword filtering found no rows on the listing page.
        if page <= 1 and keyword and not filtered:
            location = (self._page_meta.get(state_key) or ({}, {}))[0]
            sug, ok = optional(lambda: self._client.auto_suggest(keyword, location, locale=loc), [])
            if ok and sug:
                sug_rows = client.parse_auto_suggest(sug)
                filtered = client.filter_and_sort_rows(
                    sug_rows,
                    keyword=None,
                    cuisine=None,
                    min_price=min_price,
                    max_price=max_price,
                    min_rating=min_rating,
                    sort=sort,
                    limit=limit,
                )
        total = int(meta.get("totalResults") or len(filtered))
        return filtered, total

    def listing(self, query, locale: str | None = None) -> list[dict[str, Any]]:
        rows, _ = self.listing_page(query, page=1, locale=locale)
        return rows

    def search(self, query) -> list[dict[str, Any]]:
        return self.listing(query)

    def search_page(self, query) -> tuple[list[dict[str, Any]], bool]:
        rows, total = self.listing_page(query, query.start_page)
        return rows, total > 0  # past the last page it says 0 without a request

    def _facts(self, slug: str, locale: str) -> dict[str, Any]:
        """The info page: position, phone, hours, price and photos."""
        data = self._client.get_page(f"/{slug}/info", locale=locale, cache_s=reading.PAGE_S)
        return client.parse_detail(data, slug, locale=locale)

    def enrich_shortlist(self, venue, locale="en", *, on_photos=None, **_):
        """The list has no position or phone, so only the info page shows that another platform has the same restaurant.

        Zomato answers one request at a time, in over a second. Reviews and menu wait for the few places shown."""
        listed = super().enrich_shortlist(venue, locale, on_photos=on_photos)
        slug = client.slug_of(venue.get("url"))
        facts, _ = optional(lambda: self._facts(slug, locale), {}) if slug else ({}, True)
        # The list ranked the place with its own figures, and only the list has a price for one guest.
        kept = ("rating", "reviews", "price_min", "price_max", "price_text", "average_price_text")
        return {**listed, **{k: v for k, v in facts.items() if v not in (None, "", []) and not (k in kept and listed.get(k))}}

    enrich_for_ranking = enrich_shortlist

    def detail(self, url: str, locale: str = "en", *, on_details=None) -> dict[str, Any]:
        slug = client.slug_of(url)
        if not slug:
            return {}
        cache_key = f"{slug}:{locale}"
        if cache_key in self._detail_cache:
            return dict(self._detail_cache[cache_key])

        info = self._facts(slug, locale)
        if not info.get("name"):
            return info
        arrived = on_details or (lambda page: None)
        arrived(dict(info))

        failed: list[str] = []

        rev_data, rev_ok = optional(
            lambda: self._client.get_page(f"/{slug}/reviews", locale=locale, cache_s=reading.PAGE_S),
            None,
        )
        if not rev_ok:
            failed.append("reviews")
        elif rev_data:
            info["reviews_recent"] = client.parse_reviews(rev_data)
            if audit := audit_reviews(review_records(rev_data)):
                info["review_integrity"] = {"zomato": audit}
        arrived(dict(info))

        menu_data, menu_ok = optional(
            lambda: self._client.get_page(f"/{slug}/menu", locale=locale, cache_s=reading.PAGE_S),
            None,
        )
        if not menu_ok:
            failed.append("menu")
            info.update(menu_status="unavailable",menu_scope="menu_link",_menu_failed=True)
        elif menu_data:
            info.update(client.parse_menu(menu_data))

        if failed:
            info["read_failed"] = failed

        if info.get("hero_photo_urls"):
            self._photos_cache[slug] = list(info["hero_photo_urls"])
        self._detail_cache[cache_key] = dict(info)
        return info

    def card(self, url: str, locale: str = "en") -> dict[str, Any]:
        return self.detail(url, locale=locale)

    def menus(self, row: dict[str, Any] | str, locale: str = "en", info: dict[str, Any] | None = None) -> dict[str, Any]:
        target = (row.get("url") or row.get("slug") or row.get("id") or "") if isinstance(row, dict) else str(row or "")
        slug = client.slug_of(target)
        if not slug:
            return {"menu": [], "menu_sections": [], "menu_board_urls": [],"menu_status":"unavailable","menu_scope":"unavailable"}
        data, ok = optional(
            lambda: self._client.get_page(f"/{slug}/menu", locale=locale, cache_s=reading.PAGE_S),
            None,
        )
        if not ok or not data:
            return {"menu": [], "menu_sections": [], "menu_board_urls": [],"menu_status":"unavailable","menu_scope":"menu_link","_menu_failed":not ok}
        return client.parse_menu(data)

    def enrich(
        self,
        row: dict[str, Any],
        locale: str = "en",
        *,
        include_gallery: bool = True,
        menu_mode: str = "always",
        meal: str | None = None,
        on_details=None,
    ) -> dict[str, Any]:
        target = row.get("url") or row.get("slug") or row.get("id") or ""
        info = self.detail(str(target), locale=locale, on_details=on_details)
        merged = {**row, **{k: v for k, v in info.items() if v is not None}}
        if menu_mode != "never" and "menu_sections" not in info and "menu" not in (info.get("read_failed") or ()):
            loaded = self.menus(merged, locale=locale)
            merged.update(loaded)
        if include_gallery and not merged.get("hero_photo_urls"):
            merged["hero_photo_urls"] = self.gallery(merged, locale=locale)
        return merged

    def gallery(self, url: dict[str, Any] | str, locale: str = "en") -> list[str]:
        target = (url.get("url") or url.get("slug") or url.get("id") or "") if isinstance(url, dict) else str(url or "")
        slug = client.slug_of(target)
        if not slug:
            return []
        if self._photos_cache.get(slug):
            return list(self._photos_cache[slug])
        data = self._client.get_page(f"/{slug}/photos", locale=locale, cache_s=reading.LIST_S)
        urls = client.parse_photos(data)
        if urls:
            self._photos_cache[slug] = list(urls)
        return urls

    def _resolve_res_id(self, venue: dict[str, Any] | str, locale: str = "en") -> tuple[str | None, str | None]:
        if isinstance(venue, dict):
            if venue.get("res_id"):
                return str(venue["res_id"]), client.slug_of(venue.get("slug") or venue.get("url"))
            target = venue.get("booking_url") or venue.get("url") or venue.get("slug") or venue.get("id") or ""
        else:
            target = str(venue or "")
        slug = client.slug_of(target)
        if slug:
            info = self.detail(slug, locale=locale)
            return info.get("res_id") or None, slug
        raw = str(target).strip()
        if raw.isdigit():
            return raw, None
        return None, None

    def availability_slots(
        self,
        venue: dict[str, Any] | str,
        date: str | None = None,
        people: int = 2,
        locale: str = "en",
        meal: str | None = None,
    ) -> list[str]:
        res_id, _ = self._resolve_res_id(venue, locale=locale)
        if not res_id:
            return []
        visit_date = date or _today_dubai()
        slots = self._client.get_time_slots(res_id, visit_date, people, locale=locale)
        return client.parse_time_slots(slots, meal=meal)

    def booking_check(
        self,
        url: str,
        date: str | None = None,
        people: int = 2,
        meal: str | None = None,
        locale: str = "en",
        time: str | None = None,
    ) -> dict[str, Any]:
        slug = client.slug_of(url)
        if not slug:
            return {"provider": client.PROVIDER, "available": False, "slots": [], "error": "Invalid Zomato URL"}
        visit_date = date or _today_dubai()
        info = self.detail(slug, locale=locale)
        res_id = info.get("res_id")
        book_page, _ = optional(
            lambda: self._client.get_page(f"/{slug}/book", locale=locale, cache_s=0),
            None,
        )
        book_meta = client.parse_booking_page(book_page) if book_page else {}
        raw_slots = (
            self._client.get_time_slots(res_id, visit_date, people, locale=locale)
            if res_id
            else []
        )
        slots = client.parse_time_slots(raw_slots, meal=meal)
        days, why = {row["value"]: row for row in book_meta.get("dates") or []}, None
        last = max(days, default=None)
        if not slots:
            sizes = days.get(visit_date) or {}
            why = ("not_open_yet" if last and visit_date > last else None) or day_times.outside_limits(
                int(people), sizes.get("minPartySize"), sizes.get("maxPartySize"))
            why = why or day_times.other_party(int(people), lambda two: res_id and client.parse_time_slots(
                self._client.get_time_slots(res_id, visit_date, two, locale=locale), meal=meal))
        return {
            "provider": client.PROVIDER,
            "url": client.restaurant_url(slug, "book", locale=locale),
            "name": info.get("name") or "",
            "res_id": res_id,
            "date": visit_date,
            "people": int(people),
            "meal": meal,
            "available": bool(slots),
            "slots": slots,
            "slot_count": len(slots),
            **day_times.listed(slots, time, why, last),
            "booking_limits": day_times.limits(*((days.get(visit_date) or {}).get(key) for key in ("minPartySize", "maxPartySize")), last),
            "min_party_size": book_meta.get("min_party_size"),
            "max_party_size": book_meta.get("max_party_size"),
            "notice": book_meta.get("notice") or "",
            "unavailable_message": book_meta.get("unavailable_message") or "",
        }


def create_catalog() -> ZomatoCatalog:
    """Factory entry point used by ``providers/registry.py``."""
    return ZomatoCatalog()


def booking_check(args) -> dict[str, Any]:
    """CLI entry point for ``booking-check --provider zomato``."""
    catalog = create_catalog()
    url = getattr(args, "url", None) or getattr(args, "restaurant_id", None) or ""
    date = getattr(args, "date", None)
    people = getattr(args, "people", 2) or 2
    meal = getattr(args, "meal", None)
    locale = getattr(args, "locale", None) or getattr(args, "lang", None) or "en"
    return catalog.booking_check(url, date=date, people=people, meal=meal, locale=locale, time=getattr(args, "time", None))

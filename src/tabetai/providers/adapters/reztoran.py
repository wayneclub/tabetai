"""Read-only Reztoran adapter backed by ``www.reztoran.com`` and ``widget.reztoran.com``.

Supports:
- ``search`` / ``recommend`` with server-side filters (``q``, ``ulke``, ``sehir``,
  ``semt``, ``mutfak``, ``fiyat``, ``kart``, ``hizmet``, ``sirala``) and client-side
  refinement (keyword, cuisine, price tier, rating, sort, limit).
- ``detail`` / ``card`` / ``gallery`` with ratings, awards, gallery photos, address,
  coordinates, Google Maps CID link, FAQs, opening hours, and booking/menu links.
- ``menu`` from ``widget.reztoran.com/siparisal/...`` when the venue offers ordering.
- ``vacancy`` / ``booking_check`` via pure-HTTP ``/v2/api/<enc>/availability`` JSON.
- Multi-language support for widget pages and availability (``tr``, ``en``, ``de``,
  ``nl``, ``es``).

Never submits, modifies, or cancels reservations.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from tabetai.providers.adapters import day_times, list_workflow
from tabetai.providers.adapters.review_list import ReviewList
from tabetai.providers.clients import reztoran as client
from tabetai.providers.transport.cooldown import optional


def restaurant_id(value: str | None) -> str | None:
    """Return the Reztoran slug extracted from ``value``."""
    return client.slug_of(value)


def booking_link(value: str | None, locale: str = "en") -> str | None:
    """Return the canonical HTTPS Reztoran restaurant URL (or localized widget URL)."""
    if isinstance(value, str) and client.is_widget_url(value, kind="rezervasyonal"):
        return client.with_query_param(value, "lang", client.widget_locale(locale))
    slug = client.slug_of(value)
    return client.restaurant_url(slug) if slug else None


def _price_tiers_for(min_price: int | None, max_price: int | None) -> list[int] | None:
    """Map numeric ordinal price bounds (1..4) to ``fiyat`` checkboxes."""
    lo = min_price if isinstance(min_price, int) and 1 <= min_price <= 4 else None
    hi = max_price if isinstance(max_price, int) and 1 <= max_price <= 4 else None
    if lo is None and hi is None:
        return None
    return list(range(lo or 1, (hi or 4) + 1))


_ISTANBUL = timezone(timedelta(hours=3))


class ReztoranCatalog(ReviewList):
    """Read-only Reztoran catalog implementation."""

    accepts_preferences = True
    detail_has_photos = True
    menus_apart = True
    search_shows_times = False

    def __init__(self, reztoran_client: client.ReztoranClient | None = None):
        self._client = reztoran_client or client.ReztoranClient()
        self._photos_cache: dict[str, list[str]] = {}
        self._detail_cache: dict[str, dict[str, Any]] = {}

    def restaurant_id(self, value: str | None) -> str | None:
        return client.slug_of(value)

    def booking_link(self, value: str | None, locale: str = "en") -> str | None:
        return booking_link(value, locale)

    def supports_area(self, market: str | None, area: str | None) -> bool:
        if market and market.upper() not in client.COUNTRY_PARAMS:
            return False
        if not area:
            return True
        return bool(client.resolve_city(area) or client.resolve_district(area))

    def listing(self, query, locale: str | None = None) -> list[dict[str, Any]]:
        area = getattr(query, "area", None)
        market = getattr(query, "market", None)
        keyword = getattr(query, "keyword", None)
        genre = getattr(query, "genre", None)
        sort = getattr(query, "sort", None)
        min_rating = getattr(query, "min_rating", None)
        min_price = getattr(query, "min_price", None)
        max_price = getattr(query, "max_price", None)
        limit = getattr(query, "limit", None)

        country = client.COUNTRY_PARAMS.get((market or "").upper())
        city = client.resolve_city(area)
        district = client.resolve_district(area)
        cuisine = client.resolve_cuisine(genre)
        tiers = _price_tiers_for(min_price, max_price)

        html = self._client.fetch_directory(
            q=keyword,
            country=country if not city else None,
            city=city,
            district=district,
            cuisine=cuisine,
            price_tiers=tiers,
            sort=sort,
        )
        rows = client.parse_directory(html)
        return client.filter_and_sort_rows(
            rows,
            keyword=None,  # server already filtered by `q`
            cuisine=None if cuisine else genre,
            min_price=min_price if tiers else None,
            max_price=max_price if tiers else None,
            min_rating=min_rating,
            sort=sort,
            limit=limit,
        )

    def listing_page(self, query, page: int = 1, locale: str | None = None) -> tuple[list[dict[str, Any]], int]:
        if page > 1:
            return [], 1
        return self.listing(query, locale=locale), 1

    def search(self, query) -> list[dict[str, Any]]:
        return self.listing(query)

    def detail(self, url: str, locale: str = "en") -> dict[str, Any]:
        slug = client.slug_of(url)
        if not slug:
            raise ValueError(f"Not a Reztoran restaurant URL or slug: {url!r}")
        html = self._client.fetch_detail(slug)
        info = client.parse_detail(html, slug)
        if info.get("hero_photo_urls"):
            self._photos_cache[slug] = list(info["hero_photo_urls"])
        self._detail_cache[slug] = info
        return info

    def menu(self, url: str, locale: str = "en") -> dict[str, Any]:
        slug = client.slug_of(url)
        if not slug:
            return {"dishes": [], "menu": [], "menu_status": "unavailable", "menu_scope":"unavailable"}
        info = self._detail_cache.get(slug) or self.detail(slug, locale=locale)
        menu_url = info.get("menu_url")
        if not menu_url:
            return {"dishes": [], "menu": [], "menu_status": "unavailable", "menu_scope":"unavailable"}
        html = self._client.fetch_menu_page(menu_url, locale=locale)
        items = client.parse_menu_page(html)
        if not items and "restoran=" not in menu_url and any(
            marker in html for marker in ("Şube Seçin", "Select Branch", "Filiale wählen", "Selecteer filiaal", "Seleccionar sucursal")
        ):
            branch_url = client.with_query_param(client.with_query_param(menu_url, "restoran", slug), "branch", "1")
            html = self._client.fetch_menu_page(branch_url, locale=locale)
            items = client.parse_menu_page(html)
            if items:
                menu_url = branch_url
        return {
            "dishes": items,
            "menu": [{**item,"source_url":client.with_query_param(menu_url,"lang",client.widget_locale(locale))} for item in items],
            "menu_url": client.with_query_param(menu_url, "lang", client.widget_locale(locale)),
            "menu_status": "loaded" if items else "link_only",
            "menu_scope": "ordering_items" if items else "menu_link",
            "menu_source": "ordering_menu",
        }

    def menus(self, row: dict[str, Any] | str, locale: str = "en", info: dict[str, Any] | None = None) -> dict[str, Any]:
        target = list_workflow.target_of(row, "url", "id") if isinstance(row, dict) else str(row)
        return self.menu(str(target), locale=locale)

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
        if menu_mode != "never" and merged.get("menu_url"):
            loaded, ok = optional(lambda: self.menu(str(target), locale=locale), None)
            if ok and isinstance(loaded, dict):
                merged.update(loaded)
            else:
                merged.update(menu_status="partial" if merged.get("menu") else "link_only",menu_scope="menu_link",_menu_failed=True)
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

    def _resolve_widget(self, target: str, locale: str = "en") -> tuple[str | None, dict[str, Any]]:
        if client.is_widget_url(target, kind="rezervasyonal"):
            wurl = target
        else:
            slug = client.slug_of(target)
            if not slug:
                return None, {}
            info = self._detail_cache.get(slug) or self.detail(slug, locale=locale)
            wurl = info.get("booking_url")
            if not wurl:
                return None, {}
        html = self._client.fetch_widget_page(wurl, locale=locale)
        return wurl, client.parse_widget_page(html)

    def availability_slots(
        self,
        venue: dict[str, Any] | str,
        date: str,
        people: int = 2,
        locale: str = "en",
        meal: str | None = None,
    ) -> list[str]:
        target = venue.get("booking_url") or venue.get("url") or venue.get("id") if isinstance(venue, dict) else str(venue)
        wurl, meta = self._resolve_widget(str(target), locale=locale)
        api_url = meta.get("api_availability")
        if not api_url:
            return []
        payload = self._client.fetch_availability(api_url, date=date, people=int(people))
        normalized = client.normalize_availability(payload, date=date, people=int(people), meal=meal)
        return normalized["slots"]


def create_catalog(reztoran_client: client.ReztoranClient | None = None) -> ReztoranCatalog:
    return ReztoranCatalog(reztoran_client=reztoran_client)


def booking_check(args, *, catalog: ReztoranCatalog | None = None) -> dict[str, Any]:
    """Read-only availability check for ``tabetai_cli.py booking-check --provider reztoran``."""
    target = getattr(args, "url", None) or getattr(args, "restaurant_id", None)
    if not target:
        raise ValueError("booking-check requires --url or --restaurant-id for reztoran")
    date = getattr(args, "date", None)
    if not date:
        raise ValueError("booking-check requires --date (YYYY-MM-DD) for reztoran")
    people = int(getattr(args, "people", 2) or 2)
    meal = getattr(args, "meal", None)
    locale = getattr(args, "locale", "en") or "en"

    cat = catalog or create_catalog()
    wurl, meta = cat._resolve_widget(str(target), locale=locale)
    if not wurl or not meta.get("api_availability"):
        return {
            "source": client.PROVIDER,
            "status": "unavailable",
            "available": False,
            "date": date,
            "people": people,
            "meal": meal,
            "slots": [],
            **day_times.listed([], None, "no_online_booking"),
            "booking_url": wurl,
            "locale": client.widget_locale(locale),
        }

    payload = cat._client.fetch_availability(meta["api_availability"], date=date, people=people)
    result = client.normalize_availability(payload, date=date, people=people, meal=meal)
    limits = result["party_limits"]
    last = (datetime.now(_ISTANBUL) + timedelta(days=limits["max_days_ahead"])).strftime("%Y-%m-%d") if limits["max_days_ahead"] else None
    why = (day_times.outside_limits(people, limits["min"], limits["max"]) or ("not_open_yet" if last and date > last else None)
           or ("sold_out" if any(area["slots"] for area in result["areas"]) else None))
    return {
        "source": client.PROVIDER,
        **result,
        **day_times.listed(result["slots"], getattr(args, "time", None), why, last),
        "booking_limits": day_times.limits(limits["min"], limits["max"], last),
        "booking_url": client.with_query_param(wurl, "lang", client.widget_locale(locale)),
        "guest_booking": True,
        "account_required": False,
        "languages": meta.get("languages") or list(client.SUPPORTED_WIDGET_LOCALES),
        "address": meta.get("address"),
        "name": meta.get("name"),
        "locale": client.widget_locale(locale),
    }

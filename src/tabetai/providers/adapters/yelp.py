"""Read-only Yelp adapter backed by pure-HTTP GraphQL persisted queries.

This adapter exposes Yelp through Tabetai's ``VenueCatalog`` interface so
``--provider yelp`` and ``https://www.yelp.com/biz/...`` URLs resolve cleanly
through ``providers.registry``. It never submits, edits, or cancels bookings.

Operations beyond ``GetSuggestions`` require Yelp's 22-character ``encBizId``.
``providers.yelp.resolve_enc_biz_id`` turns an alias or URL into that id over
the same GraphQL endpoint, and ``EncBizIdPool`` caches the mapping locally.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from tabetai.domain.venue import same_listing
from tabetai.ports.catalog import SearchQuery
from tabetai.providers import yelp as client

WEB_BASE = "https://www.yelp.com"


def restaurant_id(value: str | None) -> str | None:
    """Return a Yelp ``encBizId`` or normalized alias extracted from ``value``."""
    if client.is_enc_biz_id(value):
        return value
    return client.normalize_alias(value)


def booking_link(value: str | None, locale: str = "tw") -> str | None:
    """Return the canonical HTTPS Yelp business URL for an alias or URL."""
    alias = client.normalize_alias(value)
    # An alias can have 22 characters too (taste-of-japan-chicago). An id has capitals.
    if not alias or client.is_enc_biz_id(value) and value != value.lower():
        return None
    return f"{WEB_BASE}/biz/{quote(alias, safe='-_.~')}"


def _format_address(location: dict[str, Any] | None) -> str | None:
    if not isinstance(location, dict):
        return None
    addr = location.get("address")
    if not isinstance(addr, dict):
        return None
    parts = [
        addr.get("addressLine1"),
        addr.get("addressLine2"),
        addr.get("addressLine3"),
        addr.get("city"),
        addr.get("regionCode"),
        addr.get("postalCode"),
    ]
    text = ", ".join(p.strip() for p in parts if isinstance(p, str) and p.strip())
    return text or None


def _categories(biz: dict[str, Any]) -> list[str]:
    rows = biz.get("categories") or []
    return [r["title"] for r in rows if isinstance(r, dict) and isinstance(r.get("title"), str) and r["title"]]


def _photo_url(biz: dict[str, Any]) -> str | None:
    primary = biz.get("primaryPhoto") or {}
    photo_url = primary.get("photoUrl") or {}
    url = photo_url.get("url")
    return url if isinstance(url, str) and url else None


def _normalize_hours(hours_biz: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(hours_biz, dict):
        return []
    op_hours = hours_biz.get("operationHours") or {}
    week = op_hours.get("regularHoursMergedWithSpecialHoursForCurrentWeek") or []
    result: list[dict[str, Any]] = []
    for day in week:
        if not isinstance(day, dict):
            continue
        result.append(
            {
                "dayIndex": day.get("dayIndex"),
                "hours": day.get("hours") or [],
                "isClosed": bool(day.get("isClosed")),
            }
        )
    return result


def _normalize_review(node: dict[str, Any]) -> dict[str, Any]:
    author = node.get("author") or {}
    created = node.get("createdAt") or {}
    text_obj = node.get("text") or {}
    return {
        "id": node.get("encid"),
        "rating": node.get("rating"),
        "author": author.get("displayName"),
        "author_location": author.get("displayLocation"),
        "created_at": created.get("localDateTimeForBusiness"),
        "excerpt": text_obj.get("full") if isinstance(text_obj, dict) else None,
        "language": text_obj.get("language") if isinstance(text_obj, dict) else None,
    }


def _normalize_business(
    biz: dict[str, Any],
    *,
    hours_biz: dict[str, Any] | None = None,
    map_biz: dict[str, Any] | None = None,
    review_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    enc_id = biz.get("encid")
    alias = biz.get("alias")
    url = booking_link(alias) if alias else None
    price_range = biz.get("priceRange") or {}
    phone = (biz.get("phoneNumber") or {}).get("formatted")
    geo = ((map_biz or biz).get("location") or {}).get("geoCoordinate") or {}
    venue: dict[str, Any] = {
        "provider": "yelp",
        "provider_id": f"yelp:{enc_id}" if enc_id else None,
        "encBizId": enc_id,
        "alias": alias,
        "name": biz.get("name"),
        "url": url,
        "rating": biz.get("rating"),
        "reviews": biz.get("reviewCount"),
        "price_range": price_range.get("display") if isinstance(price_range, dict) else None,
        "categories": _categories(biz),
        "address": _format_address(biz.get("location")),
        "telephone": phone if isinstance(phone, str) and phone else None,
        "geo": {"lat": geo["latitude"], "lng": geo["longitude"]} if geo.get("latitude") and geo.get("longitude") else None,
        "photo_url": _photo_url(biz),
    }
    if hours_biz is not None:
        venue["is_closed"] = bool(hours_biz.get("isClosed"))
        venue["hours"] = _normalize_hours(hours_biz)
    if review_data is not None:
        venue["review_counts_by_rating"] = review_data.get("reviewCountsByRating")
        venue["review_counts_by_language"] = review_data.get("reviewCountsByLanguage")
        venue["reviews_recent"] = [_normalize_review(r) for r in review_data.get("reviews") or []]
    return venue


class YelpCatalog:
    """Read-only ``VenueCatalog`` implementation for Yelp."""

    def __init__(self, *, pool: client.EncBizIdPool | None = None, opener=None):
        self._pool = pool
        self._opener = opener

    def restaurant_id(self, url: str) -> str | None:
        return restaurant_id(url)

    def booking_link(self, url: str, locale: str = "tw") -> str | None:
        return booking_link(url, locale)

    def search(self, query: SearchQuery) -> list[dict[str, Any]]:
        prefix = (query.keyword or query.genre or "").strip()
        location = (query.area or "").strip()
        if not prefix or not location:
            return []
        suggestions = client.suggest(prefix, location, opener=self._opener, pool=self._pool)
        limit = max(1, int(query.limit or 10))
        biz_hits = [row for row in suggestions if row.get("type") == "business" and row.get("alias")][:limit]
        resolved_ids: list[str] = []
        for hit in biz_hits:
            try:
                enc_id = client.resolve_enc_biz_id(hit["alias"], opener=self._opener, pool=self._pool)
            except (KeyError, client.YelpQueryError, ValueError, OSError):
                continue
            if enc_id not in resolved_ids:
                resolved_ids.append(enc_id)

        hydrated_by_alias: dict[str, dict[str, Any]] = {}
        if resolved_ids:
            try:
                listed = client.business_list(
                    resolved_ids, include_map=True, locale=query.locale, opener=self._opener, pool=self._pool
                )
            except (KeyError, client.YelpQueryError, ValueError, OSError):
                listed = {"businesses": [], "map": []}
            map_by_id = {b.get("encid"): b for b in listed.get("map") or [] if isinstance(b, dict)}
            for biz in listed.get("businesses") or []:
                if not isinstance(biz, dict):
                    continue
                norm = _normalize_business(biz, map_biz=map_by_id.get(biz.get("encid")))
                if norm.get("alias"):
                    hydrated_by_alias[client.normalize_alias(norm["alias"]) or norm["alias"]] = norm

        results: list[dict[str, Any]] = []
        for hit in biz_hits:
            alias_norm = client.normalize_alias(hit["alias"]) or hit["alias"]
            if alias_norm in hydrated_by_alias:
                facts = hydrated_by_alias[alias_norm]
                # The facts often lack an address. The suggestion's street still proves which shop it is.
                results.append({**facts, "address": facts.get("address") or hit.get("subtitle")})
            else:
                results.append(
                    {
                        "provider": "yelp",
                        "provider_id": None,
                        "encBizId": None,
                        "alias": hit["alias"],
                        "name": hit.get("title"),
                        "area": hit.get("subtitle"),
                        "url": booking_link(hit["alias"]),
                        "identity_status": "needs_enc_biz_id",
                    }
                )
        return results

    def counterpart(self, place: dict[str, Any], market: str, locale: str = "tw") -> dict[str, Any] | None:
        """Yelp's page of a known restaurant, including its rating when the alias resolves."""
        city = ", ".join(part.strip() for part in (place.get("address") or "").split(",")[-2:])
        # Google adds the city to some names: "Sushi Nova - Chicago".
        names = dict.fromkeys((place["name"], place["name"].split(" - ")[0].strip()))
        rows = next((found for name in names if (found := self.search(SearchQuery(area=city, keyword=name, limit=5)))), [])
        for row in rows:
            if row.get("url") and same_listing(place, {**row, "address": row.get("address") or row.get("area")}):
                return row
        return None

    def detail(self, url: str, locale: str = "tw", *, max_review_pages: int = 1, per_page: int = 10) -> dict[str, Any]:
        details = client.business_details(url, opener=self._opener, pool=self._pool)
        review_data = client.all_reviews(
            details["encBizId"],
            per_page=per_page,
            max_pages=max_review_pages,
            opener=self._opener,
            pool=self._pool,
        )
        biz = details.get("jsonld") or {}
        if not biz:
            biz = {"encid": details["encBizId"], "alias": review_data.get("alias"), "name": review_data.get("name")}
        venue = _normalize_business(biz, hours_biz=details.get("hours"), review_data=review_data)
        venue["not_recommended"] = details.get("not_recommended")
        venue["services"] = details.get("services")
        return venue

    def enrich(
        self,
        venue: dict[str, Any],
        locale: str = "tw",
        *,
        include_gallery: bool = True,
        meal: str | None = None,
        menu_mode: str = "always",
    ) -> dict[str, Any]:
        target = venue.get("encBizId") or venue.get("url") or venue.get("alias")
        if not target:
            raise ValueError("venue must include encBizId, url, or alias")
        info = self.detail(target, locale, max_review_pages=1, per_page=10)
        if include_gallery:
            info["photos"] = self.gallery(info, locale).get("photos", [])
        return info

    def gallery(self, venue: dict[str, Any], locale: str = "tw", *, categories=(1, 3, 4)) -> dict[str, Any]:
        target = venue.get("encBizId") or venue.get("url") or venue.get("alias")
        if not target:
            raise ValueError("venue must include encBizId, url, or alias")
        enc_id = client._require_enc_biz_id(target, pool=self._pool, opener=self._opener)
        photo_map = client.scrollable_photos([enc_id], opener=self._opener, pool=self._pool)
        photos: list[str] = []
        for item in photo_map.get(enc_id, []):
            url = (item.get("photoUrl") or {}).get("url")
            if isinstance(url, str) and url and url not in photos:
                photos.append(url)
        alias = venue.get("alias")
        return {
            "provider": "yelp",
            "encBizId": enc_id,
            "url": booking_link(alias) if alias else venue.get("url"),
            "photos": photos,
            "count": len(photos),
        }


def create_catalog() -> YelpCatalog:
    """Factory called by ``providers.registry``."""
    return YelpCatalog()

"""Read-only iFoodie adapter backed by the signed-out JSON API.

This adapter exposes iFoodie through Tabetai's ``VenueCatalog`` interface so
``--provider ifoodie`` and iFoodie restaurant URLs resolve through
``providers.registry``. It never submits, edits, or cancels bookings.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any
from urllib.parse import urlsplit

from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters.review_list import ReviewList
from tabetai.providers import ifoodie as client

WEB_BASE = "https://ifoodie.tw"


def restaurant_id(value: str | None) -> str | None:
    """Return the iFoodie restaurant id extracted from ``value``."""
    return client.restaurant_id(value)


def booking_link(value: str | None, locale: str = "tw") -> str | None:
    """Return the canonical HTTPS iFoodie restaurant URL."""
    ident = client.restaurant_id(value)
    if ident:
        return client.restaurant_url(ident)
    if isinstance(value, str) and value.startswith("https://") and client.restaurant_id(value):
        return value.split("?", 1)[0]
    return None


def _rating(row: dict[str, Any]) -> float | None:
    value = row.get("ifoodie_rating")
    if isinstance(value, (int, float)) and value > 0:
        return float(value)
    return None


def _reviews(row: dict[str, Any]) -> int | None:
    value = row.get("visit_cnt")
    return value if isinstance(value, int) else None


def _price(row: dict[str, Any]) -> str | None:
    amount = row.get("avg_price")
    if isinstance(amount, (int, float)) and amount > 0:
        return f"TWD {int(amount)}"
    return None


def _geo(row: dict[str, Any]) -> dict[str, float] | None:
    lat, lng = row.get("lat"), row.get("lng")
    if isinstance(lat, (int, float)) and isinstance(lng, (int, float)):
        return {"lat": lat, "lng": lng}
    return None


def _photo(url: Any) -> str | None:
    if not isinstance(url, str):
        return None
    if url.startswith("http://"):
        url = "https://" + url[len("http://"):]
    return url if url.startswith("https://") else None


def _embeddable(url: str | None) -> bool:
    host = urlsplit(url or "").hostname or ""
    return host == "pic.pimg.tw" or host.endswith(".googleusercontent.com") or host.endswith(".ggpht.com")


def _cover(row: dict[str, Any]) -> str | None:
    candidates = [_photo(row.get("cover_url"))]
    for item in row.get("ai_photos") or []:
        if isinstance(item, dict):
            candidates.append(_photo(item.get("url")))
    photos = [url for url in candidates if url]
    return next((url for url in photos if _embeddable(url)), photos[0] if photos else None)


def _snippet(row: dict[str, Any]) -> list[dict[str, Any]]:
    checkin = row.get("primary_checkin")
    if isinstance(checkin, dict) and isinstance(checkin.get("message"), str) and checkin.get("message").strip():
        return [_normalize_review(checkin)]
    return []


def _normalize_row(row: dict[str, Any]) -> dict[str, Any]:
    ident = row.get("id")
    name = row.get("name") or row.get("store_name")
    return {
        "provider": "ifoodie",
        "provider_id": f"ifoodie:{ident}" if ident else None,
        "id": ident,
        "name": name,
        "url": client.restaurant_url(ident, name if isinstance(name, str) else None),
        "rating": _rating(row),
        "reviews": _reviews(row),
        "price_range": _price(row),
        "categories": [item for item in (row.get("categories") or []) if isinstance(item, str)],
        "address": row.get("address") if isinstance(row.get("address"), str) else None,
        "telephone": row.get("phone") if isinstance(row.get("phone"), str) and row.get("phone") else None,
        "geo": _geo(row),
        "photo_url": _cover(row),
        "reviews_recent": _snippet(row),
    }


def _normalize_review(node: dict[str, Any]) -> dict[str, Any]:
    user = node.get("user") if isinstance(node.get("user"), dict) else {}
    rating = node.get("rating")
    excerpt = node.get("message")
    return {
        "id": node.get("id"),
        "rating": rating if isinstance(rating, (int, float)) and rating > 0 else None,
        "author": user.get("display_name"),
        "created_at": node.get("updated"),
        "excerpt": excerpt if isinstance(excerpt, str) else None,
        "language": "zh-TW",
    }


def _passes_rating(row: dict[str, Any], minimum: float | None) -> bool:
    if minimum is None:
        return True
    rating = row.get("rating")
    return isinstance(rating, (int, float)) and rating >= minimum


def _photo_urls(detail: dict[str, Any], gallery: list[dict[str, Any]], reviews: list[dict[str, Any]]) -> list[str]:
    photos: list[str] = []

    def add(url: Any) -> None:
        cleaned = _photo(url)
        if cleaned and cleaned not in photos:
            photos.append(cleaned)

    add(detail.get("cover_url"))
    for item in detail.get("ai_photos") or []:
        if isinstance(item, dict):
            add(item.get("url"))
    for item in gallery:
        add(item.get("src") or item.get("thumb"))
    for item in reviews:
        add(item.get("photo"))
        for url in item.get("photos") or []:
            add(url)
    return photos


class IFoodieCatalog(ReviewList):
    """Read-only ``VenueCatalog`` implementation for iFoodie."""

    def __init__(self, *, opener=None):
        self._opener = opener

    def restaurant_id(self, url: str) -> str | None:
        return restaurant_id(url)

    def booking_link(self, url: str, locale: str = "tw") -> str | None:
        return booking_link(url, locale)

    @staticmethod
    def supports_area(market, area):
        return market == "TW" and bool(client.resolve_place(area)[0])

    def listing(self, query: SearchQuery):
        if query.market != "TW" or not client.resolve_place(query.area or "")[0]:
            raise ValueError("Unsupported Taiwan area")
        rows = self.search(replace(query, pages=1, sort=None))
        return self.candidates(rows, query, {"ifoodie.tw", "www.ifoodie.tw"})

    def search(self, query: SearchQuery) -> list[dict[str, Any]]:
        area = (query.area or "").strip()
        if not area:
            return []
        city, district = client.resolve_place(area)
        if not city:
            return []
        words = (query.keyword or " ".join(query.dish) or query.genre or "").strip()
        queries = client.search_queries(words) or [None]
        limit = max(1, int(query.limit or 10))
        pages = max(1, int(query.pages or 1))
        page_size = 30
        start = max(0, (int(query.start_page or 1) - 1) * page_size)
        local_sort = (query.sort or "").strip().lower()
        sort = client.api_sort(query.sort) or (None if words else "popular")
        price = client.price_level(query.budget_max)
        filtered = query.min_rating is not None or query.budget_min is not None or query.budget_max is not None
        max_pages = max(pages, 4) if filtered else pages
        want = limit * 3 if local_sort in ("rating", "highest_rated", "score", "reviews", "review_count", "popular") else limit
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        for text in queries:
            for page in range(max_pages):
                listed = client.explore(
                    city=city,
                    area=district,
                    query=text,
                    sort=sort,
                    limit=page_size,
                    offset=start + page * page_size,
                    price_level=price,
                    opener=self._opener,
                )
                batch = listed.get("restaurants") or []
                for item in batch:
                    row = _normalize_row(item)
                    key = row.get("id") or row.get("url")
                    if not row.get("name") or not row.get("url") or key in seen:
                        continue
                    if query.budget_min is not None:
                        amount = item.get("avg_price")
                        if isinstance(amount, (int, float)) and amount < query.budget_min:
                            continue
                    if query.budget_max is not None:
                        amount = item.get("avg_price")
                        if isinstance(amount, (int, float)) and amount > query.budget_max:
                            continue
                    if not _passes_rating(row, query.min_rating):
                        continue
                    seen.add(key)
                    rows.append(row)
                if len(batch) < page_size or len(rows) >= want:
                    break
            if len(rows) >= want:
                break
        if local_sort in ("rating", "highest_rated", "score"):
            rows.sort(key=lambda row: (row.get("rating") is not None, row.get("rating") or 0, row.get("reviews") or 0), reverse=True)
        elif local_sort in ("reviews", "review_count", "popular"):
            rows.sort(key=lambda row: (row.get("reviews") or 0, row.get("rating") or 0), reverse=True)
        return rows[:limit]

    def detail(self, url: str, locale: str = "tw", *, max_review_pages: int = 1, per_page: int = 10) -> dict[str, Any]:
        ident = client.restaurant_id(url)
        if not ident:
            raise ValueError("iFoodie detail needs a restaurant URL or restaurant id")
        info = client.restaurant(ident, opener=self._opener)
        reviews: list[dict[str, Any]] = []
        raw_reviews: list[dict[str, Any]] = []
        for page in range(max(1, int(max_review_pages))):
            batch = client.checkins(ident, limit=per_page, offset=page * per_page, opener=self._opener)
            raw_reviews.extend(batch)
            reviews.extend(_normalize_review(row) for row in batch)
            if len(batch) < per_page:
                break
        row = _normalize_row(info)
        row.update({
            "description": info.get("ai_intro") or info.get("ai_long"),
            "hours": info.get("opening_hours_list") or info.get("opening_hours"),
            "reviews_recent": reviews,
            "review_counts_by_rating": info.get("rating_distribution"),
            "dishes": info.get("dishes") or info.get("dish_names"),
            "photo_url": _cover(info),
        })
        return row

    def enrich(
        self,
        venue: dict[str, Any],
        locale: str = "tw",
        *,
        include_gallery: bool = True,
        meal: str | None = None,
        menu_mode: str = "always",
    ) -> dict[str, Any]:
        target = venue.get("url") or venue.get("id")
        if not target:
            raise ValueError("venue must include url or id")
        info = self.detail(str(target), locale, max_review_pages=1, per_page=10)
        if include_gallery:
            info["photos"] = self.gallery(info, locale).get("photos", [])
        return info

    def gallery(self, venue: dict[str, Any], locale: str = "tw", *, categories=(1, 3, 4)) -> dict[str, Any]:
        target = venue.get("url") or venue.get("id")
        if not target:
            raise ValueError("venue must include url or id")
        ident = client.restaurant_id(str(target))
        if not ident:
            raise ValueError("iFoodie gallery needs a restaurant URL or restaurant id")
        detail = client.restaurant(ident, opener=self._opener)
        gallery = client.photos(ident, opener=self._opener)
        reviews = client.checkins(ident, limit=20, opener=self._opener)
        photos = _photo_urls(detail, gallery, reviews)
        return {
            "provider": "ifoodie",
            "id": ident,
            "url": client.restaurant_url(ident, detail.get("name")),
            "photos": photos,
            "count": len(photos),
        }


def create_catalog() -> IFoodieCatalog:
    """Factory called by ``providers.registry``."""
    return IFoodieCatalog()

"""Read-only OpenRice adapter backed by signed-out JSON.

This adapter exposes OpenRice through Tabetai's ``VenueCatalog`` interface so
``--provider openrice`` and OpenRice restaurant URLs resolve through
``providers.registry``. It never submits, edits, or cancels bookings.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any
from urllib.parse import urlsplit

from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters.review_list import ReviewList
from tabetai.providers.clients import openrice as client

WEB_BASE = "https://www.openrice.com"
_PRICE_BANDS = {
    1: "Below $50",
    2: "$51-100",
    3: "$101-200",
    4: "$201-400",
    5: "$401-800",
    6: "Above $800",
}
_DAYS = {1: "Sun", 2: "Mon", 3: "Tue", 4: "Wed", 5: "Thu", 6: "Fri", 7: "Sat"}


def restaurant_id(value: str | None) -> str | None:
    """Return the OpenRice poi id extracted from ``value``."""
    return client.restaurant_id(value)


def booking_link(value: str | None, locale: str = "tw") -> str | None:
    """Return the canonical HTTPS OpenRice restaurant URL."""
    ident = client.restaurant_id(value)
    return client.restaurant_url(ident, locale=locale) if ident else None


def _embeddable(url: str | None) -> bool:
    host = urlsplit(url or "").hostname or ""
    return host.endswith(".orstatic.com") or host == "orstatic.com"


def _rating(row: dict[str, Any]) -> float | None:
    value = row.get("scoreOverall")
    if isinstance(value, (int, float)) and value > 0:
        score = float(value) if value <= 5 else float(value) / 10.0
        return round(score, 2)
    return None


def _reviews(row: dict[str, Any]) -> int | None:
    value = row.get("reviewCount")
    return value if isinstance(value, int) else None


def _price(row: dict[str, Any]) -> str | None:
    value = row.get("priceUI")
    if isinstance(value, str) and value.strip():
        return value.strip()
    band = row.get("priceRangeId")
    return _PRICE_BANDS.get(band) if isinstance(band, int) else None


def _geo(row: dict[str, Any]) -> dict[str, float] | None:
    lat, lng = row.get("mapLatitude"), row.get("mapLongitude")
    if isinstance(lat, (int, float)) and isinstance(lng, (int, float)):
        return {"lat": float(lat), "lng": float(lng)}
    return None


def _phone(row: dict[str, Any]) -> str | None:
    phones = row.get("phones")
    if isinstance(phones, list):
        for value in phones:
            if isinstance(value, str) and value.strip():
                return value.strip()
    if isinstance(phones, str) and phones.strip():
        return phones.strip()
    return None


def _categories(row: dict[str, Any]) -> list[str]:
    names = []
    for item in list(row.get("categoriesUI") or []) + list(row.get("categories") or []):
        name = item.get("name") if isinstance(item, dict) else item
        if isinstance(name, str) and name.strip() and name.strip() not in names:
            names.append(name.strip())
    return names


def _cover(row: dict[str, Any]) -> str | None:
    candidates = [client.photo_url(row.get("doorPhoto"))]
    for item in row.get("photos") or []:
        candidates.append(client.photo_url(item))
    photos = [url for url in candidates if url]
    return next((url for url in photos if _embeddable(url)), photos[0] if photos else None)


def _hours(row: dict[str, Any]) -> str | None:
    hours = row.get("poiHours") if isinstance(row.get("poiHours"), list) else []
    lines = []
    for item in hours:
        if not isinstance(item, dict):
            continue
        if item.get("isHoliday") or item.get("isHolidayEve") or item.get("dateFrom"):
            continue
        day = _DAYS.get(item.get("dayOfWeek"), item.get("dayOfWeek"))
        if item.get("isClose"):
            lines.append(f"{day} closed" if day is not None else "closed")
            continue
        windows = []
        for start_key, end_key in (("period1Start", "period1End"), ("period2Start", "period2End"), ("period3Start", "period3End")):
            start, end = item.get(start_key), item.get(end_key)
            if isinstance(start, str) and isinstance(end, str) and start and end:
                windows.append(f"{start[:5]}–{end[:5]}")
        if windows:
            lines.append(f"{day} {', '.join(windows)}" if day is not None else ", ".join(windows))
    return " / ".join(lines) or None


def _url(row: dict[str, Any], locale: str = "tw") -> str | None:
    path = row.get("urlUI")
    if isinstance(path, str) and path.startswith("/"):
        return f"{WEB_BASE}{path.split('?', 1)[0]}"
    ident = row.get("poiId")
    name = row.get("nameUI") or row.get("name")
    return client.restaurant_url(str(ident) if ident is not None else None, name if isinstance(name, str) else None, locale)


def _normalize_review(node: dict[str, Any]) -> dict[str, Any]:
    user = node.get("user") if isinstance(node.get("user"), dict) else {}
    photos = []
    for item in node.get("photos") or []:
        url = client.photo_url(item)
        if url:
            photos.append(url)
    excerpt = client.plain(node.get("body") or node.get("title"))
    return {
        "id": node.get("reviewId"),
        "rating": client.review_rating(node.get("scoreOverall") or node.get("rating")),
        "author": user.get("username") or user.get("fullname"),
        "created_at": node.get("submitTime"),
        "excerpt": excerpt,
        "language": node.get("language") or node.get("formLanguage"),
        "photos": photos,
        "photo": photos[0] if photos else None,
    }


def _normalize_dish(row: Any) -> dict[str, Any] | None:
    if isinstance(row, str) and row.strip():
        return {"name": row.strip()}
    if not isinstance(row, dict):
        return None
    name = row.get("name") or row.get("dishName") or row.get("title")
    if not isinstance(name, str) or not name.strip():
        return None
    item: dict[str, Any] = {"name": name.strip()}
    price = row.get("price")
    if isinstance(price, (int, float)) and price > 0:
        item["price"] = int(price)
        item["price_text"] = f"HKD {int(price)}"
    photo = client.photo_url(row.get("photo") or row.get("photoUrl"))
    if photo:
        item["photo_url"] = photo
    return item


def _menu_fields(detail: dict[str, Any], reviews: list[dict[str, Any]]) -> dict[str, Any]:
    dishes = []
    photos = []
    for row in list(detail.get("popularDishes") or []) + list(detail.get("listings") or []):
        item = _normalize_dish(row)
        if item and item not in dishes:
            dishes.append(item)
    for review in reviews:
        for row in review.get("reviewRecommendDishes") or []:
            item = _normalize_dish(row)
            if item and item not in dishes:
                dishes.append(item)
            photo = item.get("photo_url") if item else None
            if photo and photo not in photos:
                photos.append(photo)
    loaded = bool(dishes or photos)
    return {
        "dishes": dishes,
        "menu": dishes,
        "menu_photos": photos,
        "menu_status": "loaded" if loaded else "unavailable",
    }


def _normalize_row(row: dict[str, Any], area: str | None = None, locale: str = "tw") -> dict[str, Any]:
    ident = str(row.get("poiId") or "")
    categories = _categories(row)
    photo = _cover(row)
    district = row.get("district") if isinstance(row.get("district"), dict) else {}
    address = row.get("addressUI") or row.get("address")
    if isinstance(district.get("name"), str) and isinstance(address, str) and district["name"] not in address:
        address = f"{address}, {district['name']}"
    return {
        "provider": "openrice",
        "provider_id": f"openrice:{ident}" if ident else None,
        "id": ident or None,
        "name": row.get("nameUI") or row.get("name"),
        "url": _url(row, locale),
        "rating": _rating(row),
        "reviews": _reviews(row),
        "price_range": _price(row),
        "categories": categories,
        "cuisine": categories[0] if categories else None,
        "area_genre": f"{area} / {categories[0]}" if area and categories else (categories[0] if categories else area),
        "address": address if isinstance(address, str) else None,
        "telephone": _phone(row),
        "geo": _geo(row),
        "photo_url": photo if _embeddable(photo) else photo,
        "reviews_recent": [],
    }


def _passes_rating(row: dict[str, Any], minimum: float | None) -> bool:
    if minimum is None:
        return True
    rating = row.get("rating")
    return isinstance(rating, (int, float)) and rating >= minimum


def _photo_urls(detail: dict[str, Any], source: dict[str, Any], reviews: list[dict[str, Any]]) -> list[str]:
    photos: list[str] = []

    def add(url: Any) -> None:
        cleaned = url if isinstance(url, str) and url.startswith("https://") and _embeddable(url) else client.photo_url(url)
        if cleaned and cleaned not in photos:
            photos.append(cleaned)

    add(detail.get("photo_url"))
    add(source.get("doorPhoto"))
    for item in source.get("photos") or []:
        add(item)
    for item in reviews:
        add(item.get("photo"))
        for url in item.get("photos") or []:
            add(url)
    return photos


class OpenRiceCatalog(ReviewList):
    """Read-only ``VenueCatalog`` implementation for OpenRice."""

    def __init__(self, *, opener=None):
        self._opener = opener

    def restaurant_id(self, url: str) -> str | None:
        return restaurant_id(url)

    def booking_link(self, url: str, locale: str = "tw") -> str | None:
        return booking_link(url, locale)

    @staticmethod
    def supports_area(market, area):
        return market == "HK" and bool((area or "").strip())

    def listing(self, query: SearchQuery):
        if query.market != "HK" or not (query.area or "").strip():
            raise ValueError("Unsupported Hong Kong area")
        rows = self.search(replace(query, pages=1, sort=None))
        return self.candidates(rows, query, {"www.openrice.com", "openrice.com"})

    def search(self, query: SearchQuery) -> list[dict[str, Any]]:
        area = (query.area or "").strip()
        if not area:
            return []
        words = (query.keyword or " ".join(query.dish) or query.genre or "").strip()
        queries = client.search_queries(words) or [None]
        where = client.place_query(area)
        limit = max(1, int(query.limit or 10))
        pages = max(1, int(query.pages or 1))
        page_size = 15
        start = max(0, (int(query.start_page or 1) - 1) * page_size)
        local_sort = (query.sort or "").strip().lower()
        filtered = query.min_rating is not None
        max_pages = max(pages, 3) if filtered or local_sort in ("rating", "highest_rated", "score") else pages
        want = limit * 3 if local_sort in ("rating", "highest_rated", "score", "reviews", "review_count", "popular") else limit
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        listed_genre = bool(query.genre and not query.keyword)
        for text in queries:
            for page in range(max_pages):
                listed = client.search(
                    what=text,
                    where=where,
                    start=start + page * page_size,
                    rows=page_size,
                    sort=query.sort,
                    locale=query.locale,
                    opener=self._opener,
                )
                batch = listed.get("restaurants") or []
                for item in batch:
                    row = _normalize_row(item, area, query.locale)
                    key = row.get("id") or row.get("url")
                    if not row.get("name") or not row.get("url") or key in seen:
                        continue
                    if not _passes_rating(row, query.min_rating):
                        continue
                    if listed_genre:
                        row["genre_listed"] = True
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

    def detail(
        self,
        url: str,
        locale: str = "tw",
        *,
        max_review_pages: int = 1,
        per_page: int = 10,
        include_menu: bool = True,
    ) -> dict[str, Any]:
        ident = client.restaurant_id(url)
        if not ident:
            raise ValueError("OpenRice detail needs a restaurant URL or restaurant id")
        reviews: list[dict[str, Any]] = []
        raw_reviews: list[dict[str, Any]] = []
        poi = None
        page_size = max(1, int(per_page))
        for page in range(max(1, int(max_review_pages))):
            batch = client.reviews(ident, start=page * page_size, rows=page_size, locale=locale, opener=self._opener)
            items = batch.get("items") or []
            raw_reviews.extend(items)
            reviews.extend(_normalize_review(item) for item in items)
            if poi is None:
                for item in items:
                    node = item.get("poi") if isinstance(item.get("poi"), dict) else None
                    if node and str(node.get("poiId")) == str(ident):
                        poi = node
                        break
            if len(items) < page_size:
                break
        if poi is None:
            poi = client.restaurant(
                ident,
                name=client.name_hint(url),
                locale=locale,
                opener=self._opener,
            )
        if not poi.get("poiHours") or not (poi.get("priceUI") or poi.get("priceRangeId")):
            hint = poi.get("nameUI") or poi.get("name")
            listed = client.search(what=hint, rows=15, locale=locale, opener=self._opener) if hint else {"restaurants": []}
            for item in listed.get("restaurants") or []:
                if str(item.get("poiId")) == str(ident):
                    merged = dict(item)
                    for key, value in poi.items():
                        if value not in (None, "", [], {}):
                            merged[key] = value
                    poi = merged
                    break
        row = _normalize_row(poi, locale=locale)
        row.update({
            "hours": _hours(poi),
            "reviews_recent": [item for item in reviews if item.get("excerpt")],
            "photo_url": _cover(poi) or row.get("photo_url"),
        })
        if include_menu:
            row.update(_menu_fields(poi, raw_reviews))
        return row

    def menus(self, venue: dict[str, Any], locale: str = "tw", info: dict | None = None) -> dict[str, Any]:
        if isinstance(info, dict) and info.get("menu") is not None:
            return {
                "dishes": info.get("dishes") or info.get("menu") or [],
                "menu": info.get("menu") or [],
                "menu_photos": info.get("menu_photos") or [],
                "menu_status": info.get("menu_status") or ("loaded" if info.get("menu") else "unavailable"),
            }
        target = venue.get("url") or venue.get("id")
        if not target:
            raise ValueError("OpenRice menus need a restaurant URL or restaurant id")
        detail = self.detail(str(target), locale, include_menu=True)
        return {
            "dishes": detail.get("dishes") or [],
            "menu": detail.get("menu") or [],
            "menu_photos": detail.get("menu_photos") or [],
            "menu_status": detail.get("menu_status") or "unavailable",
        }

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
        info = self.detail(str(target), locale, max_review_pages=1, include_menu=menu_mode != "never")
        if include_gallery:
            info["photos"] = self.gallery(info, locale).get("photos", [])
        return info

    def gallery(self, venue: dict[str, Any], locale: str = "tw", *, categories=(1, 3, 4)) -> dict[str, Any]:
        target = venue.get("url") or venue.get("id")
        if not target:
            raise ValueError("venue must include url or id")
        ident = client.restaurant_id(str(target))
        if not ident:
            raise ValueError("OpenRice gallery needs a restaurant URL or restaurant id")
        detail = venue if venue.get("photo_url") else self.detail(str(target), locale)
        raw_reviews = []
        poi = None
        for page in range(3):
            batch = client.reviews(ident, start=page * 15, rows=15, locale=locale, opener=self._opener)
            items = batch.get("items") or []
            raw_reviews.extend(items)
            if poi is None:
                for item in items:
                    node = item.get("poi") if isinstance(item.get("poi"), dict) else None
                    if node and str(node.get("poiId")) == str(ident):
                        poi = node
                        break
            if len(items) < 15:
                break
        reviews = [_normalize_review(item) for item in raw_reviews]
        photos = _photo_urls(detail, poi or {}, reviews)
        return {
            "provider": "openrice",
            "id": ident,
            "url": detail.get("url") or client.restaurant_url(ident, locale=locale),
            "photos": photos,
            "count": len(photos),
        }


def create_catalog() -> OpenRiceCatalog:
    """Factory called by ``providers.registry``."""
    return OpenRiceCatalog()

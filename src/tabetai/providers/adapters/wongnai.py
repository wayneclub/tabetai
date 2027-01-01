"""Read-only Wongnai adapter backed by signed-out HTML.

This adapter exposes Wongnai through Tabetai's ``VenueCatalog`` interface so
``--provider wongnai`` and Wongnai restaurant URLs resolve through
``providers.registry``. It never submits, edits, or cancels bookings.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any
from urllib.parse import urlsplit

from tabetai.domain.review_integrity import audit as audit_reviews
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters.list_workflow import (
    BY_RATING, collect, genre_mark, known_menu, limit, order, ranked, target_of, with_gallery,
)
from tabetai.providers.adapters.review_list import ReviewList
from tabetai.providers.clients import listing
from tabetai.providers.clients import wongnai as client

WEB_BASE = "https://www.wongnai.com"
_EMBED_HOSTS = ("img.wongnai.com", "img1.wongnai.com")
_DAYS = {1: "Sun", 2: "Mon", 3: "Tue", 4: "Wed", 5: "Thu", 6: "Fri", 7: "Sat"}


def restaurant_id(value: str | None) -> str | None:
    """Return the Wongnai public id or slug extracted from ``value``."""
    return client.restaurant_id(value)


def booking_link(value: str | None, locale: str = "tw") -> str | None:
    """Return the canonical HTTPS Wongnai restaurant URL."""
    ident = client.restaurant_id(value)
    return client.restaurant_url(ident) if ident else None


def _embeddable(url: str | None) -> bool:
    host = urlsplit(url or "").hostname or ""
    return host in _EMBED_HOSTS or host.endswith(".wongnai.com")


def _rating(row: dict[str, Any]) -> float | None:
    statistic = row.get("statistic") if isinstance(row.get("statistic"), dict) else {}
    value = row.get("rating")
    if not isinstance(value, (int, float)) or value <= 0:
        value = statistic.get("rating")
    if isinstance(value, (int, float)) and value > 0:
        return round(float(value), 2)
    return None


def _reviews(row: dict[str, Any]) -> int | None:
    statistic = row.get("statistic") if isinstance(row.get("statistic"), dict) else {}
    value = statistic.get("numberOfReviews")
    return value if isinstance(value, int) else None


def _price(row: dict[str, Any]) -> str | None:
    price = row.get("priceRange") if isinstance(row.get("priceRange"), dict) else {}
    for key in ("name", "label"):
        value = price.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _geo(row: dict[str, Any]) -> dict[str, float] | None:
    lat, lng = row.get("lat"), row.get("lng")
    if isinstance(lat, (int, float)) and isinstance(lng, (int, float)):
        return {"lat": float(lat), "lng": float(lng)}
    return None


def _address(row: dict[str, Any]) -> str | None:
    contact = row.get("contact") if isinstance(row.get("contact"), dict) else {}
    address = contact.get("address") if isinstance(contact.get("address"), dict) else {}
    parts = []
    for key in ("street", "hint"):
        value = address.get(key)
        if isinstance(value, str) and value.strip():
            parts.append(value.strip())
    for key in ("subDistrict", "district", "city"):
        node = address.get(key)
        name = node.get("name") if isinstance(node, dict) else node
        if isinstance(name, str) and name.strip() and name.strip() not in parts:
            parts.append(name.strip())
    return ", ".join(parts) or None


def _phone(row: dict[str, Any]) -> str | None:
    contact = row.get("contact") if isinstance(row.get("contact"), dict) else {}
    for key in ("phoneno", "callablePhoneno"):
        value = contact.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    numbers = contact.get("callablePhoneNumbers")
    if isinstance(numbers, list):
        for value in numbers:
            if isinstance(value, str) and value.strip():
                return value.strip()
    return None


def _categories(row: dict[str, Any]) -> list[str]:
    names = []
    for item in row.get("categories") or []:
        if not isinstance(item, dict):
            continue
        name = item.get("internationalName") or item.get("name")
        if isinstance(name, str) and name.strip() and name.strip() not in names:
            names.append(name.strip())
    return names


def _cover(row: dict[str, Any]) -> str | None:
    for key in ("defaultPhoto", "mainPhoto", "coverPhoto"):
        url = client.photo_url(row.get(key))
        if url:
            return url
    photos = row.get("photos") if isinstance(row.get("photos"), dict) else {}
    page = photos.get("page") if isinstance(photos.get("page"), dict) else {}
    for item in page.get("entities") or []:
        url = client.photo_url(item)
        if url:
            return url
    return None


def _hours(row: dict[str, Any]) -> str | None:
    hours = row.get("hours") if isinstance(row.get("hours"), list) else []
    lines = []
    for item in hours:
        if not isinstance(item, dict):
            continue
        start, end = item.get("from"), item.get("to")
        if isinstance(start, str) and isinstance(end, str):
            day = _DAYS.get(item.get("day"), item.get("day"))
            lines.append(f"{day} {start}–{end}" if day is not None else f"{start}–{end}")
    return " / ".join(lines) or None


def _normalize_review(node: dict[str, Any]) -> dict[str, Any]:
    reviewer = node.get("reviewerProfile") if isinstance(node.get("reviewerProfile"), dict) else {}
    photos = []
    for item in node.get("photos") or node.get("previewPhotos") or []:
        url = client.photo_url(item)
        if url:
            photos.append(url)
    excerpt = client.plain(node.get("description") or node.get("summary"))
    rating = node.get("rating")
    return {
        "id": node.get("id"),
        "rating": rating if isinstance(rating, (int, float)) and rating > 0 else None,
        "author": reviewer.get("name"),
        "created_at": ((node.get("reviewedTime") or {}) if isinstance(node.get("reviewedTime"), dict) else {}).get("iso")
        or node.get("reviewedTime"),
        "excerpt": excerpt,
        "language": "th",
        "photos": photos,
        "photo": photos[0] if photos else None,
    }


def _normalize_dish(row: dict[str, Any]) -> dict[str, Any] | None:
    name = row.get("name") if isinstance(row.get("name"), str) else None
    if not name or not name.strip():
        return None
    item: dict[str, Any] = {"name": name.strip(), "source": "dish_hint"}
    price = row.get("price") if isinstance(row.get("price"), dict) else {}
    text = price.get("text")
    if isinstance(text, str) and text.strip():
        item["price_text"] = text.strip()
        if text.strip().startswith("THB "):
            item["currency"] = "THB"
    if isinstance(price.get("currency"), str) and price["currency"].strip():
        item["currency"] = price["currency"].strip()
    amount = price.get("exact")
    if isinstance(amount, (int, float)) and not isinstance(amount, bool) and amount > 0:
        item["price"] = amount
    if isinstance(row.get("description"), str) and row["description"].strip():
        item["description"] = row["description"].strip()
    for field in ("name_original", "category", "section", "variant", "currency"):
        value = row.get(field)
        if isinstance(value, str) and value.strip():
            item[field] = value.strip()
    for field in ("notes", "dietary_labels", "variations", "options"):
        if isinstance(row.get(field), list):
            item[field] = row[field]
    return item


def _menu_fields(detail: dict[str, Any]) -> dict[str, Any]:
    favourites = detail.get("favourites") if isinstance(detail.get("favourites"), dict) else {}
    dishes = []
    photos = []
    dish_photos = []
    for key in ("menuWithPhotos", "menuWithoutPhotos"):
        for row in favourites.get(key) or []:
            if not isinstance(row, dict):
                continue
            item = _normalize_dish(row)
            if item and item not in dishes:
                dishes.append(item)
            url = client.photo_url(row.get("photo") or row.get("coverPhoto"))
            if url and url not in dish_photos:
                dish_photos.append(url)
                if item:
                    item["photo_url"] = url
    business = detail.get("business") if isinstance(detail.get("business"), dict) else detail
    menu = business.get("menu") if isinstance(business.get("menu"), dict) else {}
    for item in menu.get("photos") or []:
        url = client.photo_url(item)
        if url and url not in photos:
            photos.append(url)
    for item in business.get("topFavourites") or []:
        name = item.get("name") if isinstance(item, dict) else item
        if isinstance(name, str) and name.strip() and not any(dish["name"] == name.strip() for dish in dishes):
            dishes.append({"name": name.strip(), "source": "dish_hint"})
    loaded = bool(dishes or photos)
    return {
        "dishes": dishes,
        "menu": dishes,
        "menu_photos": photos,
        "food_photo_urls": dish_photos,
        "menu_status": "partial" if loaded else "unavailable",
        "menu_scope": "menu_photos" if photos else "dish_hints" if dishes else "unavailable",
        "menu_source": "popular_dishes",
        "menu_hints_only": True,
    }


def _normalize_row(row: dict[str, Any], area: str | None = None) -> dict[str, Any]:
    ident = str(row.get("publicId") or "")
    categories = _categories(row)
    photo = _cover(row)
    return {
        "provider": "wongnai",
        "provider_id": f"wongnai:{ident}" if ident else None,
        "id": ident or None,
        "name": row.get("displayName") or row.get("name"),
        "url": client.restaurant_url(ident),
        "rating": _rating(row),
        "reviews": _reviews(row),
        "price_range": _price(row),
        "categories": categories,
        "cuisine": categories[0] if categories else None,
        "area_genre": listing.area_genre(area, categories),
        "address": _address(row),
        "telephone": _phone(row),
        "geo": _geo(row),
        "photo_url": photo if _embeddable(photo) else photo,
        "reviews_recent": [],
    }


def _photo_urls(detail: dict[str, Any], gallery: list[dict[str, Any]], reviews: list[dict[str, Any]]) -> list[str]:
    photos: list[str] = []

    def add(url: Any) -> None:
        cleaned = client.photo_url(url)
        if cleaned and cleaned not in photos:
            photos.append(cleaned)

    add(detail.get("photo_url"))
    for item in gallery:
        add(item)
    for item in reviews:
        add(item.get("photo"))
        for url in item.get("photos") or []:
            add(url)
    for url in detail.get("menu_photos") or []:
        add(url)
    return photos


_PAGE = 20


class WongnaiCatalog(ReviewList):
    """Read-only ``VenueCatalog`` implementation for Wongnai."""

    def __init__(self, *, opener=None):
        self._opener = opener

    def restaurant_id(self, url: str) -> str | None:
        return restaurant_id(url)

    def booking_link(self, url: str, locale: str = "tw") -> str | None:
        return booking_link(url, locale)

    @staticmethod
    def supports_area(market, area):
        return market == "TH" and bool((area or "").strip())

    def listing(self, query: SearchQuery):
        if query.market != "TH" or not (query.area or "").strip():
            raise ValueError("Unsupported Thailand area")
        rows = self.search(replace(query, pages=1, sort=None))
        return self.candidates(rows, query, {"www.wongnai.com", "wongnai.com"})

    def search(self, query: SearchQuery) -> list[dict[str, Any]]:
        area = (query.area or "").strip()
        if not area:
            return []
        words = (query.keyword or " ".join(query.dish) or client.cuisine_query(query.genre) or "").strip()
        queries = client.search_queries(words) or [None]
        pages = max(1, int(query.pages or 1))
        if query.min_rating is not None or order(query) in BY_RATING:
            pages = max(pages, 3)

        def fetch(text, page):
            return client.list_restaurants(
                area=area, query=text, page=page, page_size=_PAGE,
                sort=query.sort, locale=query.locale, opener=self._opener,
            ).get("restaurants") or []

        rows = collect(query, queries, fetch, lambda item: _normalize_row(item, area), page_size=_PAGE, pages=pages)
        return [{**row, **genre_mark(query)} for row in ranked(rows, query)[:limit(query)]]

    def detail(
        self,
        url: str,
        locale: str = "tw",
        *,
        max_review_pages: int = 1,
        per_page: int = 10,
        include_menu: bool = True,
        include_reviews: bool = True,
    ) -> dict[str, Any]:
        ident = client.restaurant_id(url)
        if not ident:
            raise ValueError("Wongnai detail needs a restaurant URL or restaurant id")
        payload = client.restaurant(ident, locale=locale, opener=self._opener)
        business = payload["business"]
        row = _normalize_row(business)
        reviews = [_normalize_review(item) for item in payload.get("reviews") or []]
        if include_reviews and (max_review_pages > 1 or (not reviews and row.get("reviews") != 0)):
            start_page = 2 if reviews else 1
            for page in range(start_page, max(1, int(max_review_pages)) + 1):
                batch = client.reviews(ident, page=page, locale=locale, opener=self._opener)
                items = batch.get("items") or []
                reviews.extend(_normalize_review(item) for item in items)
                if not batch.get("next") or not items:
                    break
        name_only = business.get("nameOnly")
        if isinstance(name_only, dict):
            name_only = name_only.get("english") or name_only.get("primary") or name_only.get("thai")
        if audit := audit_reviews([dict(id=r.get("id"), text=r.get("excerpt")) for r in reviews]):
            row["review_integrity"] = {"wongnai": audit}
        row.update({
            "description": name_only if isinstance(name_only, str) and name_only.strip() and name_only != row.get("name") else None,
            "hours": _hours(business),
            "reviews_recent": [item for item in reviews if item.get("excerpt")],
            "review_counts_by_rating": ((business.get("statistic") or {}) if isinstance(business.get("statistic"), dict) else {}).get("ratingDistribution"),
            "photo_url": _cover(business) or row.get("photo_url"),
        })
        if include_menu:
            row.update(_menu_fields(payload))
        return row

    def menu_detail(self, url: str, locale: str = "tw") -> dict:
        return self.detail(url, locale, include_reviews=False)

    @staticmethod
    def area_scope(area: str | None) -> str | None:
        """The host may choose here too. No regional food is on file for this scope."""
        return f"wongnai/{area}" if area else None

    def enrich_shortlist(self, venue: dict[str, Any], locale: str = "tw", *, on_photos=None, **_) -> dict[str, Any]:
        """The place page and what guests wrote. The menu is on the same page or waits for the choice."""
        info = self.enrich(venue, locale, include_gallery=False, menu_mode="never")
        info["hero_photo_urls"] = [url for url in [info.get("photo_url") or venue.get("photo_url")] if url]
        if on_photos:
            on_photos(info["hero_photo_urls"])
        return info

    enrich_for_ranking = enrich_shortlist

    def menus(self, venue: dict[str, Any], locale: str = "tw", info: dict | None = None) -> dict[str, Any]:
        if (known := known_menu(info, "food_photo_urls")) is not None:
            return dict(known, **{k: info[k] for k in ("menu_scope", "menu_source", "menu_hints_only") if k in info})
        target = venue.get("url") or venue.get("id")
        ident = client.restaurant_id(str(target)) if target is not None else None
        if not ident:
            raise ValueError("Wongnai menus need a restaurant URL or restaurant id")
        return _menu_fields(client.restaurant(ident, locale=locale, opener=self._opener))

    def enrich(
        self,
        venue: dict[str, Any],
        locale: str = "tw",
        *,
        include_gallery: bool = True,
        meal: str | None = None,
        menu_mode: str = "always",
    ) -> dict[str, Any]:
        target = target_of(venue, "url", "id")
        return with_gallery(self, self.detail(str(target), locale, include_menu=menu_mode != "never"), locale, include_gallery)

    def gallery(self, venue: dict[str, Any], locale: str = "tw", *, categories=(1, 3, 4)) -> dict[str, Any]:
        target = target_of(venue, "url", "id")
        ident = client.restaurant_id(str(target))
        if not ident:
            raise ValueError("Wongnai gallery needs a restaurant URL or restaurant id")
        detail = venue if venue.get("photo_url") else self.detail(str(target), locale, include_menu=False)
        gallery = []
        for page in range(1, 4):
            batch = client.photos(ident, page=page, locale=locale, opener=self._opener)
            items = batch.get("items") or []
            gallery.extend(items)
            if not batch.get("next") or not items:
                break
        reviews = venue.get("reviews_recent") or []
        photos = _photo_urls(detail, gallery, reviews)
        return {
            "provider": "wongnai",
            "id": ident,
            "url": client.restaurant_url(ident),
            "photos": photos,
            "count": len(photos),
        }


def create_catalog() -> WongnaiCatalog:
    """Factory called by ``providers.registry``."""
    return WongnaiCatalog()

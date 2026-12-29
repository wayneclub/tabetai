"""Read-only Naver Place adapter backed by signed-out GraphQL.

This adapter exposes Naver Place through Tabetai's ``VenueCatalog`` interface so
``--provider naver`` and Naver Place restaurant URLs resolve through
``providers.registry``. It never submits, edits, or cancels bookings.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

from tabetai.domain.market_food import search_word
from tabetai.providers.menu_evidence import verify_shortlist
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.clients import naver as client

WEB_BASE = "https://m.place.naver.com"
_TAG_RE = re.compile(r"<[^>]+>")
_EMBED_HOSTS = (
    "ldb-phinf.pstatic.net",
    "pup-review-phinf.pstatic.net",
    "naverbooking-phinf.pstatic.net",
    "blogfiles.pstatic.net",
)


def restaurant_id(value: str | None) -> str | None:
    """Return the Naver Place id extracted from ``value``."""
    return client.restaurant_id(value)


def booking_link(value: str | None, locale: str = "tw") -> str | None:
    """Return the canonical HTTPS Naver Place restaurant URL."""
    ident = client.restaurant_id(value)
    if ident:
        return client.restaurant_url(ident)
    if isinstance(value, str) and value.startswith("https://") and client.restaurant_id(value):
        return value.split("?", 1)[0]
    return None


def _plain(text: Any) -> str | None:
    if not isinstance(text, str):
        return None
    cleaned = _TAG_RE.sub("", text).strip()
    return cleaned or None


def _geo(row: dict[str, Any]) -> dict[str, float] | None:
    point = row.get("coordinate") if isinstance(row.get("coordinate"), dict) else row
    try:
        lng = float(point.get("x"))
        lat = float(point.get("y"))
    except (TypeError, ValueError):
        return None
    return {"lat": lat, "lng": lng}


def _phone(row: dict[str, Any]) -> str | None:
    for key in ("phone", "virtualPhone"):
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    base = row.get("base") if isinstance(row.get("base"), dict) else {}
    for key in ("phone", "virtualPhone"):
        value = base.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _address(row: dict[str, Any]) -> str | None:
    for key in ("roadAddress", "address", "fullAddress"):
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _cover(row: dict[str, Any]) -> str | None:
    candidates = [client.photo_url(row.get("imageUrl"))]
    for url in row.get("imageUrls") or []:
        candidates.append(client.photo_url(url))
    photos = [url for url in candidates if url]
    return next((url for url in photos if _embeddable(url)), photos[0] if photos else None)


def _embeddable(url: str | None) -> bool:
    host = urlsplit(url or "").hostname or ""
    return host in _EMBED_HOSTS


def _snippet(row: dict[str, Any]) -> list[dict[str, Any]]:
    snippets = []
    for item in row.get("visitorReviews") or []:
        if not isinstance(item, dict):
            continue
        excerpt = _plain(item.get("review") or item.get("body"))
        if excerpt:
            snippets.append({
                "id": item.get("reviewId") or item.get("id"),
                "rating": client.parse_rating(item.get("rating")),
                "excerpt": excerpt,
                "language": item.get("language") or "ko",
            })
    return snippets


_TRENDS = {"POS_WEEKLY_POPULAR", "WEEKLY_SURGE_RESERVATION", "LOCAL_TOP_RESERVATION"}


def _signals(row):
    result = {}
    business = str(row.get("naverBookingBusinessId") or "")
    if re.fullmatch(r"[1-9][0-9]{0,14}", business):
        result["naver_booking_url"] = f"https://booking.naver.com/booking/6/bizes/{business}"
    badges = [dict(key=b["key"], text=b["text"]) for b in row.get("listBadges") or []
              if isinstance(b, dict) and b.get("key") in _TRENDS and isinstance(b.get("text"), str)]
    if badges:
        result["naver_badges"] = badges
    return result


def _normalize_row(row: dict[str, Any], area: str | None = None) -> dict[str, Any]:
    ident = str(row.get("id") or "")
    category = row["category"] if isinstance(row.get("category"), str) and row.get("category") else None
    return {
        "provider": "naver",
        "provider_id": f"naver:{ident}" if ident else None,
        "id": ident or None,
        "name": row.get("name"),
        "url": client.restaurant_url(ident),
        "rating": client.parse_rating(row.get("visitorReviewScore") or row.get("avgRating")),
        "reviews": client.parse_count(row.get("visitorReviewCount") or row.get("totalCount")),
        "categories": [category] if category else [],
        "cuisine": category,
        "area_genre": f"{area} / {category}" if area and category else (category or area),
        "address": _address(row),
        "telephone": _phone(row),
        "geo": _geo(row),
        "photo_url": _cover(row),
        "reviews_recent": _snippet(row),
        "micro_review": _plain(row.get("microReview")),
        **_signals(row),
    }


def _normalize_review(node: dict[str, Any]) -> dict[str, Any]:
    author = node.get("author") if isinstance(node.get("author"), dict) else {}
    photos = []
    for item in node.get("media") or []:
        if isinstance(item, dict):
            url = client.photo_url(item.get("thumbnail") or item.get("originalUrl"))
            if url:
                photos.append(url)
    excerpt = _plain(node.get("translatedText") or node.get("body"))
    return {
        "id": node.get("reviewId") or node.get("id"),
        "rating": client.parse_rating(node.get("rating")),
        "author": author.get("nickname") or node.get("nickname"),
        "created_at": node.get("created") or node.get("visited"),
        "excerpt": excerpt,
        "language": node.get("language") or "ko",
        "photos": photos,
        "photo": photos[0] if photos else None,
    }


def _passes_rating(row: dict[str, Any], minimum: float | None) -> bool:
    if minimum is None:
        return True
    rating = row.get("rating")
    return isinstance(rating, (int, float)) and rating >= minimum


def _detail_row(business: dict[str, Any]) -> dict[str, Any]:
    base = business.get("base") if isinstance(business.get("base"), dict) else {}
    stats = ((business.get("visitorReviewStats") or {}).get("review") or {})
    row = _normalize_row({
        **base,
        "visitorReviewScore": stats.get("avgRating"),
        "visitorReviewCount": stats.get("totalCount"),
        "imageUrl": ((((business.get("images") or {}).get("images") or [{}])[0] or {}).get("origin")),
    })
    hours = []
    for item in business.get("newBusinessHours") or []:
        if not isinstance(item, dict):
            continue
        status = item.get("businessStatusDescription") if isinstance(item.get("businessStatusDescription"), dict) else {}
        text = " ".join(part for part in (item.get("name"), status.get("status"), status.get("description")) if part)
        if text:
            hours.append(text)
    menus = []
    for item in ((business.get("placeMenus") or {}).get("items") or []):
        if isinstance(item, dict) and item.get("name"):
            menus.append({
                "name": item.get("name"),
                "price": ((item.get("price") or {}).get("displayText") if isinstance(item.get("price"), dict) else None),
                "description": item.get("description"),
            })
    photos = []
    for item in ((business.get("images") or {}).get("images") or []):
        url = client.photo_url(item.get("origin") if isinstance(item, dict) else None)
        if url:
            photos.append(url)
    row.update({
        "description": business.get("description"),
        "hours": " / ".join(hours) if hours else None,
        "dishes": menus,
        "menu": menus,
        "photos": photos,
        "photo_url": photos[0] if photos else row.get("photo_url"),
    })
    return row


def _photo_urls(detail: dict[str, Any], gallery: list[dict[str, Any]], reviews: list[dict[str, Any]]) -> list[str]:
    photos: list[str] = []

    def add(url: Any) -> None:
        cleaned = client.photo_url(url)
        if cleaned and cleaned not in photos:
            photos.append(cleaned)

    for url in detail.get("photos") or []:
        add(url)
    add(detail.get("photo_url"))
    for item in gallery:
        add(item.get("originalUrl"))
    for item in reviews:
        add(item.get("photo"))
        for url in item.get("photos") or []:
            add(url)
    return photos


class NaverCatalog:
    """Read-only ``VenueCatalog`` implementation for Naver Place."""

    def __init__(self, *, opener=None):
        self._opener = opener

    def restaurant_id(self, url: str) -> str | None:
        return restaurant_id(url)

    def booking_link(self, url: str, locale: str = "tw") -> str | None:
        return booking_link(url, locale)

    @staticmethod
    def area_scope(area: str | None) -> str | None:
        """The host may choose here too. No regional food is on file for this scope."""
        return f"naver/{area}" if area else None

    def search(self, query: SearchQuery) -> list[dict[str, Any]]:
        area = (query.area or "").strip()
        if not area:
            return []
        words = (query.keyword or " ".join(query.dish) or search_word(query.genre, "KR") or "").strip()
        theme = {"約會": "데이트", "约会": "데이트", "date night": "데이트", "デート": "데이트",
                 "一人用餐": "혼밥", "獨食": "혼밥", "独食": "혼밥", "solo dining": "혼밥", "一人飯": "혼밥"}
        text = client.search_text(area, theme[words.casefold()] + " 맛집" if words.casefold() in theme else words or None)
        listed_genre = bool(query.genre and not query.keyword)
        limit = max(1, int(query.limit or 10))
        pages = max(1, int(query.pages or 1))
        page_size = 20
        start = 1 + max(0, (int(query.start_page or 1) - 1) * page_size)
        local_sort = (query.sort or "").strip().lower()
        sort = client.sort_key(query.sort)
        filtered = query.min_rating is not None
        max_pages = max(pages, 3) if filtered or local_sort in ("rating", "highest_rated", "score") else pages
        want = limit * 3 if local_sort in ("rating", "highest_rated", "score", "reviews", "review_count", "popular") else limit
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        starts = [start + page * page_size for page in range(max_pages)]
        listed_pages = (
            [client.list_restaurants(
                text, start=starts[0], display=page_size, locale=query.locale, sort=sort, opener=self._opener
            )]
            if max_pages == 1
            else client.list_restaurant_pages(
                text, starts=starts, display=page_size, locale=query.locale, sort=sort, opener=self._opener
            )
        )
        for listed in listed_pages:
            batch = listed.get("items") or []
            for item in batch:
                row = _normalize_row(item, area)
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
        if local_sort in ("rating", "highest_rated", "score"):
            rows.sort(key=lambda row: (row.get("rating") is not None, row.get("rating") or 0, row.get("reviews") or 0), reverse=True)
        elif local_sort in ("reviews", "review_count", "popular"):
            rows.sort(key=lambda row: (row.get("reviews") or 0, row.get("rating") or 0), reverse=True)
        elif local_sort == "trending":
            # Stable partition of the fetched list, never an ordinal Naver ranking.
            rows.sort(key=lambda row: not any(b["key"].startswith(("POS_WEEKLY", "WEEKLY_"))
                                              for b in row.get("naver_badges", [])))
        return rows[:limit]

    def verify_search_menu(self, query, rows):
        def read_all(idents):
            pages = client.restaurants(idents, locale=query.locale, opener=self._opener)
            return {ident: {"menu": (page.get("placeMenus") or {}).get("items") or []} for ident, page in pages.items()
                    if str((page.get("base") or {}).get("id")) == str(ident)}

        verify_shortlist(query, rows, "naver", read_all=read_all)

    def detail(self, url: str, locale: str = "tw", *, max_review_pages: int = 1, per_page: int = 10) -> dict[str, Any]:
        ident = client.restaurant_id(url)
        if not ident:
            raise ValueError("Naver Place detail needs a restaurant URL or place id")
        business, batch, _ = client.place_page(
            ident, size=per_page, locale=locale, opener=self._opener)
        info = _detail_row(business)
        reviews: list[dict[str, Any]] = []
        items = batch.get("items") or []
        reviews.extend(_normalize_review(row) for row in items)
        after = items[-1].get("cursor") if items else None
        for _ in range(max(0, int(max_review_pages) - 1)):
            if len(items) < per_page or not after:
                break
            batch = client.reviews(ident, size=per_page, after=after, locale=locale, opener=self._opener)
            items = batch.get("items") or []
            reviews.extend(_normalize_review(row) for row in items)
            after = items[-1].get("cursor") if items else None
        info["reviews_recent"] = reviews
        return info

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

    def enrich_shortlist(self, venue: dict[str, Any], locale: str = "tw", *, on_photos=None, **_) -> dict[str, Any]:
        """The place page and what guests wrote. The full gallery has too many pages to read for a candidate."""
        info = self.detail(str(venue.get("url") or venue.get("id") or ""), locale)
        photos = (info.get("photos") or [u for u in [info.get("photo_url") or venue.get("photo_url")] if u])[:5]
        info["hero_photo_urls"] = [client.card_photo(url) for url in photos]
        info["hero_photo_url"] = next(iter(info["hero_photo_urls"]), None)  # else the original of the list row leads
        if on_photos:
            on_photos(info["hero_photo_urls"])
        return info

    enrich_for_ranking = enrich_shortlist

    def menus(self, venue: dict[str, Any], locale: str = "tw", info: dict | None = None) -> dict[str, Any]:
        known = info if isinstance(info, dict) and "dishes" in info else self.detail(str(venue.get("url") or ""), locale)
        dishes = known.get("dishes") or []
        return {"menu": dishes, "menu_status": "loaded" if dishes else "unavailable"}

    def gallery(self, venue: dict[str, Any], locale: str = "tw", *, categories=(1, 3, 4)) -> dict[str, Any]:
        target = venue.get("url") or venue.get("id")
        if not target:
            raise ValueError("venue must include url or id")
        ident = client.restaurant_id(str(target))
        if not ident:
            raise ValueError("Naver Place gallery needs a restaurant URL or place id")
        if venue.get("photos") and venue.get("reviews_recent"):
            detail = venue
            gallery = client.photos(ident, locale=locale, opener=self._opener)
            reviews = venue.get("reviews_recent")
        else:
            business, batch, gallery = client.place_page(
                ident, size=20, locale=locale, opener=self._opener, gallery=True)
            detail = venue if venue.get("photos") else _detail_row(business)
            reviews = venue.get("reviews_recent") or [
                _normalize_review(row) for row in batch.get("items") or []
            ]
        photos = _photo_urls(detail, gallery, reviews)
        return {
            "provider": "naver",
            "id": ident,
            "url": client.restaurant_url(ident),
            "photos": photos,
            "count": len(photos),
        }


def create_catalog() -> NaverCatalog:
    """Factory called by ``providers.registry``."""
    return NaverCatalog()

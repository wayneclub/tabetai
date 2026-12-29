"""Read-only Kakao Map adapter backed by signed-out HTTP.

This adapter exposes Kakao Map through Tabetai's ``VenueCatalog`` interface so
``--provider kakao`` and Kakao Map place URLs resolve through
``providers.registry``. It never submits, edits, or cancels bookings.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from tabetai.domain.market_food import search_word
from tabetai.providers.menu_evidence import verify_shortlist
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.transport.paired import detail_and_reviews
from tabetai.providers.clients import kakao as client

_EMBED_HOSTS = (
    "t1.kakaocdn.net",
    "t1.daumcdn.net",
    "img1.kakaocdn.net",
    "postfiles.pstatic.net",
    "blogfiles.pstatic.net",
)


def restaurant_id(value: str | None) -> str | None:
    """Return the Kakao Map place id extracted from ``value``."""
    return client.restaurant_id(value)


def booking_link(value: str | None, locale: str = "tw") -> str | None:
    """Return the canonical HTTPS Kakao Map place URL."""
    ident = client.restaurant_id(value)
    return client.restaurant_url(ident) if ident else None


def _embeddable(url: str | None) -> bool:
    host = urlsplit(url or "").hostname or ""
    return host in _EMBED_HOSTS


def _geo(summary: dict[str, Any]) -> dict[str, float] | None:
    point = summary.get("point") if isinstance(summary.get("point"), dict) else {}
    try:
        lat = float(point.get("lat"))
        lng = float(point.get("lon"))
    except (TypeError, ValueError):
        return None
    return {"lat": lat, "lng": lng}


def _phone(summary: dict[str, Any]) -> str | None:
    for item in summary.get("phone_numbers") or []:
        if isinstance(item, dict) and isinstance(item.get("tel"), str) and item["tel"].strip():
            return item["tel"].strip()
        if isinstance(item, str) and item.strip():
            return item.strip()
    return None


def _address(summary: dict[str, Any]) -> str | None:
    address = summary.get("address") if isinstance(summary.get("address"), dict) else {}
    for key in ("disp", "road", "jibun"):
        value = address.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _hours(panel: dict[str, Any]) -> str | None:
    hours = panel.get("open_hours") if isinstance(panel.get("open_hours"), dict) else {}
    lines = []
    week = hours.get("week_from_today") if isinstance(hours.get("week_from_today"), dict) else {}
    for period in week.get("week_periods") or []:
        if not isinstance(period, dict):
            continue
        for day in period.get("days") or []:
            if not isinstance(day, dict):
                continue
            label = day.get("day_of_the_week_desc")
            on_days = day.get("on_days") if isinstance(day.get("on_days"), dict) else {}
            window = on_days.get("start_end_time_desc")
            breaks = [part.strip() for part in (on_days.get("break_times_desc") or []) if isinstance(part, str) and part.strip()]
            closed = day.get("off_days") or day.get("day_off") or day.get("holiday_name")
            parts = [part.strip() for part in (label, window, " ".join(breaks) if breaks else None, closed if isinstance(closed, str) else None) if isinstance(part, str) and part.strip()]
            if parts:
                lines.append(" ".join(parts))
    if lines:
        return " / ".join(lines)
    headline = hours.get("headline") if isinstance(hours.get("headline"), dict) else {}
    parts = [headline.get("display_text"), headline.get("display_text_info")]
    text = " ".join(part.strip() for part in parts if isinstance(part, str) and part.strip())
    return text or None


def _price_label(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        text = value.strip().replace(",", "")
        if text.isdigit():
            return f"{int(text):,} KRW"
        return value.strip()
    if isinstance(value, (int, float)):
        return f"{int(value):,} KRW"
    return None


def _menu_desc(item: dict[str, Any]) -> str | None:
    for key in ("description", "desc", "ai_mate_desc"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    reasons = [part.strip() for part in (item.get("recommend_reasons") or []) if isinstance(part, str) and part.strip()]
    return ", ".join(reasons) or None


def _menu_item(item: dict[str, Any], *, section: str | None = None) -> dict[str, Any] | None:
    name = item.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    desc = _menu_desc(item)
    photo = client.photo_url(item.get("photo_url"))
    row = {
        "name": name.strip(),
        "description": desc,
        "desc": desc,
        "price": _price_label(item.get("price") if item.get("price") not in (None, "") else item.get("discounted_price")),
        "photo_url": photo,
        "section": section,
        "source": "official_menu",
    }
    return {key: value for key, value in row.items() if value not in (None, "")}


def parse_menus(panel: dict[str, Any] | None) -> dict[str, Any]:
    """Keep every Kakao Map menu book: official items, delivery items and menu photos."""
    data = panel if isinstance(panel, dict) else {}
    menu = data.get("menu") if isinstance(data.get("menu"), dict) else {}
    books = []
    flat: list[dict[str, Any]] = []
    photos: list[str] = []
    seen: set[tuple[str, str | None]] = set()

    def add_photos(rows: Any) -> None:
        for item in rows or []:
            url = client.photo_url(item.get("url") if isinstance(item, dict) else item)
            if url and url not in photos:
                photos.append(url)

    def add_book(title: str, items: Any) -> None:
        rows = []
        for item in items or []:
            if not isinstance(item, dict):
                continue
            row = _menu_item(item, section=title)
            if not row:
                continue
            if title in ("Delivery", "Pickup"):
                row["source"] = title.lower()
            key = (row["name"].casefold(), row.get("price"))
            if key in seen:
                continue
            seen.add(key)
            rows.append(row)
            flat.append(row)
            if row.get("photo_url") and row["photo_url"] not in photos:
                photos.append(row["photo_url"])
        if rows:
            books.append({"title": title, "currency": "KRW", "sections": [{"title": title, "items": rows, "sections": []}]})

    official = menu.get("menus") if isinstance(menu.get("menus"), dict) else {}
    add_book("Menu", official.get("items") if isinstance(official, dict) else official)
    add_photos(official.get("photos") if isinstance(official, dict) else None)
    yogiyo = menu.get("yogiyo_menus") if isinstance(menu.get("yogiyo_menus"), dict) else {}
    add_book("Delivery", yogiyo.get("items") if isinstance(yogiyo, dict) else None)
    pickup = menu.get("yogiyo_pickup_menus") if isinstance(menu.get("yogiyo_pickup_menus"), dict) else {}
    add_book("Pickup", pickup.get("items") if isinstance(pickup, dict) else None)
    loaded = bool(flat or photos)
    return {
        "dishes": flat,
        "menu": flat,
        "menus": books,
        "menu_photos": photos,
        "menu_status": "loaded" if loaded else "unavailable",
    }


def _menus(panel: dict[str, Any]) -> list[dict[str, Any]]:
    return parse_menus(panel)["dishes"]


def _photos_from_panel(panel: dict[str, Any]) -> list[str]:
    photos = []
    summary = panel.get("summary") if isinstance(panel.get("summary"), dict) else {}
    cover = client.photo_url(summary.get("main_photo_url"))
    if cover:
        photos.append(cover)
    block = panel.get("photos") if isinstance(panel.get("photos"), dict) else {}
    for item in block.get("photos") or []:
        url = client.photo_url(item.get("url") if isinstance(item, dict) else item)
        if url and url not in photos:
            photos.append(url)
    return photos


def _normalize_list_row(row: dict[str, Any], area: str | None = None) -> dict[str, Any]:
    ident = str(row.get("id") or "")
    category = row.get("category") if isinstance(row.get("category"), str) else None
    photo = client.photo_url(row.get("photo_url"))
    return {
        "provider": "kakao",
        "provider_id": f"kakao:{ident}" if ident else None,
        "id": ident or None,
        "name": row.get("name"),
        "url": client.restaurant_url(ident),
        "rating": client.parse_rating(row.get("rating")),
        "reviews": client.parse_count(row.get("reviews")),
        "categories": [category] if category else [],
        "cuisine": category,
        "area_genre": f"{area} / {category}" if area and category else (category or area),
        "address": row.get("address"),
        "telephone": None,
        "geo": None,
        "photo_url": photo if _embeddable(photo) else photo,
        "reviews_recent": [],
    }


def _normalize_review(node: dict[str, Any]) -> dict[str, Any]:
    meta = node.get("meta") if isinstance(node.get("meta"), dict) else {}
    owner = meta.get("owner") if isinstance(meta.get("owner"), dict) else {}
    photos = []
    for item in node.get("photos") or []:
        url = client.photo_url(item.get("url") if isinstance(item, dict) else item)
        if url:
            photos.append(url)
    excerpt = node.get("contents") if isinstance(node.get("contents"), str) else None
    return {
        "id": node.get("review_id"),
        "rating": client.parse_rating(node.get("star_rating")),
        "author": owner.get("nickname"),
        "created_at": node.get("registered_at") or node.get("updated_at"),
        "excerpt": excerpt.strip() if isinstance(excerpt, str) and excerpt.strip() else None,
        "language": "ko",
        "photos": photos,
        "photo": photos[0] if photos else None,
    }


def _detail_row(panel: dict[str, Any]) -> dict[str, Any]:
    summary = panel.get("summary") if isinstance(panel.get("summary"), dict) else {}
    ident = str(summary.get("confirm_id") or "")
    category = summary.get("category") if isinstance(summary.get("category"), dict) else {}
    score = ((panel.get("kakaomap_review") or {}).get("score_set")
             if isinstance(panel.get("kakaomap_review"), dict) else {}) or {}
    photos = _photos_from_panel(panel)
    menus = parse_menus(panel)
    for url in menus.get("menu_photos") or []:
        if url not in photos:
            photos.append(url)
    cuisine = category.get("name") or category.get("name3")
    row = {
        "provider": "kakao",
        "provider_id": f"kakao:{ident}" if ident else None,
        "id": ident or None,
        "name": summary.get("name"),
        "url": client.restaurant_url(ident),
        "rating": client.parse_rating(score.get("average_score")),
        "reviews": client.parse_count(score.get("review_count")),
        "categories": [cuisine] if cuisine else [],
        "cuisine": cuisine,
        "address": _address(summary),
        "telephone": _phone(summary),
        "geo": _geo(summary),
        "photo_url": photos[0] if photos else None,
        "photos": photos,
        "hours": _hours(panel),
        "dishes": menus["dishes"],
        "menu": menus["menu"],
        "menus": menus["menus"],
        "menu_photos": menus["menu_photos"],
        "menu_status": menus["menu_status"],
        "reviews_recent": [],
    }
    return row


def _passes_rating(row: dict[str, Any], minimum: float | None) -> bool:
    if minimum is None:
        return True
    rating = row.get("rating")
    return isinstance(rating, (int, float)) and rating >= minimum


class KakaoCatalog:
    """Read-only ``VenueCatalog`` implementation for Kakao Map."""

    def __init__(self, *, opener=None):
        self._opener = opener

    def restaurant_id(self, url: str) -> str | None:
        return restaurant_id(url)

    def booking_link(self, url: str, locale: str = "tw") -> str | None:
        return booking_link(url, locale)

    def search(self, query: SearchQuery) -> list[dict[str, Any]]:
        area = (query.area or "").strip()
        if not area:
            return []
        words = (query.keyword or " ".join(query.dish) or search_word(query.genre, "KR") or "").strip()
        # Kakao tokenizes the spaced drink as two filters. Preserve compound requests.
        if not query.dish and not (query.genre and query.keyword) and not query.vacancy_date:
            words = {"아이스 아메리카노": "아이스아메리카노", "떡볶이": "떡볶이 맛집"}.get(words, words)
        text = client.search_text(area, words or None)
        listed_genre = bool(query.genre and not query.keyword)
        limit = max(1, int(query.limit or 10))
        local_sort = (query.sort or "").strip().lower()
        rows: list[dict[str, Any]] = []
        items = list(client.list_restaurants(text, opener=self._opener))
        # Drink searches may return a whole page without scores. Never relax an explicit floor.
        unrated = query.default_rating and all(client.parse_rating(i.get("rating")) is None for i in items)
        for item in items:
            row = _normalize_list_row(item, area)
            if not row.get("name") or not row.get("url"):
                continue
            if unrated:
                row["unrated"] = True
            elif not _passes_rating(row, query.min_rating):
                continue
            if listed_genre:
                row["genre_listed"] = True
            rows.append(row)
        if local_sort in ("rating", "highest_rated", "score"):
            rows.sort(key=lambda row: (row.get("rating") is not None, row.get("rating") or 0, row.get("reviews") or 0), reverse=True)
        elif local_sort in ("reviews", "review_count", "popular"):
            rows.sort(key=lambda row: (row.get("reviews") or 0, row.get("rating") or 0), reverse=True)
        return rows[:limit]

    def verify_search_menu(self, query, rows):
        verify_shortlist(query, rows, "kakao", lambda ident: parse_menus(client.panel(ident, opener=self._opener)))

    def listing(self, query: SearchQuery) -> list[dict[str, Any]]:
        """Restaurants for the asked food as a second list, wide enough to compare ratings in."""
        return self.search(SearchQuery(
            area=query.area, genre=query.genre, dish=query.dish, keyword=query.keyword,
            people=query.people, locale=query.locale, market=query.market, limit=20,
            min_rating=query.min_rating, sort=query.sort,
        ))

    def detail(self, url: str, locale: str = "tw", *, max_review_pages: int = 1, per_page: int = 10) -> dict[str, Any]:
        ident = client.restaurant_id(url)
        if not ident:
            raise ValueError("Kakao Map detail needs a place URL or place id")
        info, first = detail_and_reviews(
            lambda: _detail_row(client.panel(ident, opener=self._opener)),
            lambda: client.reviews(ident, page=1, opener=self._opener),
        )
        reviews: list[dict[str, Any]] = []
        for page in range(1, max(1, int(max_review_pages)) + 1):
            batch = first if page == 1 else client.reviews(ident, page=page, opener=self._opener)
            items = batch.get("items") or []
            reviews.extend(_normalize_review(row) for row in items)
            if not batch.get("has_next") or len(items) < 1:
                break
        info["reviews_recent"] = [row for row in reviews if row.get("excerpt")]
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
        target = (info or {}).get("url") or (info or {}).get("id") or venue.get("url") or venue.get("id")
        ident = client.restaurant_id(str(target)) if target is not None else None
        if not ident:
            raise ValueError("Kakao Map menus need a place URL or place id")
        if isinstance(info, dict) and info.get("menu") is not None:
            return {
                "dishes": info.get("dishes") or info.get("menu") or [],
                "menu": info.get("menu") or [],
                "menus": info.get("menus") or [],
                "menu_photos": info.get("menu_photos") or [],
                "menu_status": info.get("menu_status") or ("loaded" if info.get("menu") else "unavailable"),
            }
        try:
            return parse_menus(client.panel(ident, opener=self._opener))
        except (ValueError, OSError):
            return {"dishes": [], "menu": [], "menus": [], "menu_photos": [], "menu_status": "unavailable", "_menu_failed": True}

    def gallery(self, venue: dict[str, Any], locale: str = "tw") -> dict[str, Any]:
        target = venue.get("url") or venue.get("id")
        if not target:
            raise ValueError("venue must include url or id")
        ident = client.restaurant_id(str(target))
        if not ident:
            raise ValueError("Kakao Map gallery needs a place URL or place id")
        detail = venue if venue.get("photos") else _detail_row(client.panel(ident, opener=self._opener))
        photos = list(detail.get("photos") or [])
        for url in detail.get("menu_photos") or []:
            cleaned = client.photo_url(url)
            if cleaned and cleaned not in photos:
                photos.append(cleaned)
        for page in range(1, 81):
            try:
                batch = client.photos(ident, page=page, opener=self._opener)
            except (ValueError, OSError):
                break
            items = batch.get("items") or []
            for item in items:
                cleaned = client.photo_url(item.get("url") if isinstance(item, dict) else item)
                if cleaned and cleaned not in photos:
                    photos.append(cleaned)
            if not batch.get("has_next") or not items:
                break
        reviews = venue.get("reviews_recent") if venue.get("reviews_recent") else [
            _normalize_review(row) for row in client.reviews(ident, opener=self._opener).get("items") or []
        ]
        for item in reviews:
            for url in item.get("photos") or []:
                cleaned = client.photo_url(url)
                if cleaned and cleaned not in photos:
                    photos.append(cleaned)
        return {
            "provider": "kakao",
            "id": ident,
            "url": client.restaurant_url(ident),
            "photos": photos,
            "count": len(photos),
        }


def create_catalog() -> KakaoCatalog:
    """Factory called by ``providers.registry``."""
    return KakaoCatalog()

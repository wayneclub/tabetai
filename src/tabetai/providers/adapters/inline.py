"""Read-only Taiwan inline.app adapter exposing search, detail, gallery, and availability reads."""

from __future__ import annotations

from typing import Any

from tabetai.ports.catalog import SearchQuery
from tabetai.providers import inline as client
from tabetai.providers.transport.cooldown import optional


def _format_price_range(price_range: dict[str, Any] | None) -> str | None:
    if not isinstance(price_range, dict):
        return None
    start = price_range.get("startPrice") or {}
    end = price_range.get("endPrice") or {}
    lo = str(start.get("units")).strip() if start.get("units") is not None else ""
    hi = str(end.get("units")).strip() if end.get("units") is not None else ""
    currency = start.get("currencyCode") or end.get("currencyCode") or ""
    if lo and hi:
        text = f"{lo}-{hi}"
    else:
        text = lo or hi
    if not text:
        return None
    return f"{currency} {text}".strip() if currency else text


def _normalize_reviews(reviews: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in reviews or []:
        if not isinstance(item, dict):
            continue
        text = (item.get("text") or "").strip()
        if not text:
            continue
        out.append(
            {
                "rating": item.get("rating"),
                "excerpt": text,
                "author": item.get("author"),
                "published_at": item.get("publishTime"),
            }
        )
    return out


def _extract_menu_photos(menus: Any) -> list[str]:
    """Flatten ``menus`` schedules (``default`` / ``repeat_weekly`` / ``time_limit``) into unique URLs."""
    if not isinstance(menus, dict):
        return []
    entries: list[tuple[int, str]] = []
    seen: set[str] = set()

    def collect(node: Any) -> None:
        if isinstance(node, dict):
            galleries = node.get("galleries")
            if isinstance(galleries, list):
                for item in galleries:
                    if not isinstance(item, dict):
                        continue
                    url = item.get("url")
                    if isinstance(url, str) and url.startswith("https://") and url not in seen:
                        seen.add(url)
                        order = item.get("sorting") if isinstance(item.get("sorting"), int) else 9999
                        entries.append((order, url))
                return
            for value in node.values():
                collect(value)
        elif isinstance(node, list):
            for value in node:
                collect(value)

    collect(menus)
    entries.sort(key=lambda pair: pair[0])
    return [url for _, url in entries]


def _normalize_venue(item: dict[str, Any], locale: str = "tw") -> dict[str, Any]:
    raw_link = item.get("bookingLink")
    parsed = client.parse_booking_url(raw_link)
    canonical = booking_link(raw_link, locale) if parsed else raw_link
    company_id = item.get("companyId") or (parsed[0] if parsed else None)
    branch_id = item.get("branchId") or (parsed[1] if parsed else None)
    vid = f"{company_id}/{branch_id}" if company_id and branch_id else branch_id

    loc = item.get("location") or {}
    lat, lng = loc.get("latitude"), loc.get("longitude")
    geo = {"lat": lat, "lng": lng} if isinstance(lat, (int, float)) and isinstance(lng, (int, float)) else None

    photos = [p for p in (item.get("photos") or []) if isinstance(p, str) and p]
    menu_photos = _extract_menu_photos(item.get("menus"))
    thumbnail = item.get("thumbnail") if isinstance(item.get("thumbnail"), str) and item.get("thumbnail") else None
    photo_url = photos[0] if photos else thumbnail

    genres = [g for g in (item.get("mainCuisineType"), item.get("subCuisineType")) if isinstance(g, str) and g.strip()]
    rating = item.get("rating")
    rating_count = item.get("ratingCount")

    row: dict[str, Any] = {
        "provider": "inline",
        "name": (item.get("name") or "").strip(),
        "url": canonical,
        "booking_url": canonical,
        "form_url": canonical,
        "id": vid,
        "provider_id": f"inline:{vid}" if vid else None,
        "company_id": company_id,
        "branch_id": branch_id,
        "google_place_id": item.get("placeId"),
        "rating": float(rating) if isinstance(rating, (int, float)) else None,
        "reviews": int(rating_count) if isinstance(rating_count, int) else None,
        "address": item.get("address"),
        "telephone": item.get("phoneNumber"),
        "geo": geo,
    }
    price_range = _format_price_range(item.get("priceRange"))
    if price_range:
        row["price_range"] = price_range
    if photos:
        row["photos"] = photos
    if menu_photos:
        row["menu_photos"] = menu_photos
    if photo_url:
        row["photo_url"] = photo_url
    if genres:
        row["genres"] = genres
    if item.get("restaurantDescription"):
        row["description"] = item["restaurantDescription"]
    if item.get("restaurantHighlight"):
        row["highlights"] = item["restaurantHighlight"]
    if item.get("weekdayDescriptions"):
        row["hours"] = item["weekdayDescriptions"]
    if item.get("awards"):
        row["awards"] = item["awards"]
    if item.get("minBookingGroupSize") is not None:
        row["min_people"] = item["minBookingGroupSize"]
    if item.get("maxBookingGroupSize") is not None:
        row["max_people"] = item["maxBookingGroupSize"]
    if item.get("canJoinOnlineWaitlist") is not None:
        row["can_join_waitlist"] = bool(item["canJoinOnlineWaitlist"])
    if item.get("country"):
        row["country"] = item["country"]
    if item.get("timezone"):
        row["timezone"] = item["timezone"]
    reviews_recent = _normalize_reviews(item.get("reviews"))
    if reviews_recent:
        row["reviews_recent"] = reviews_recent
    return row


def restaurant_id(value: str | None) -> str | None:
    """Return ``"<company_id>/<branch_id>"`` parsed from an ``inline.app`` URL."""
    parsed = client.parse_booking_url(value)
    if not parsed:
        return None
    return f"{parsed[0]}/{parsed[1]}"


def booking_link(value: str | None, locale: str = "tw") -> str | None:
    """Return a canonical HTTPS ``inline.app`` booking handoff URL."""
    parsed = client.parse_booking_url(value)
    if not parsed:
        return None
    lang = "zh-tw" if locale == "tw" else ("en" if locale == "en" else None)
    return client.canonical_url(parsed[0], parsed[1], language=lang)


class InlineCatalog:
    """Read-only ``VenueCatalog`` implementation for Taiwan ``inline.app``."""

    def __init__(self, *, opener=None):
        self._opener = opener

    def restaurant_id(self, url: str) -> str | None:
        return restaurant_id(url)

    def booking_link(self, url: str, locale: str = "tw") -> str | None:
        return booking_link(url, locale)

    def search(self, query: SearchQuery) -> list[dict[str, Any]]:
        """Search restaurants via the public ``dining.inline.app`` search API."""
        parts: list[str] = []
        for raw in (query.area, query.keyword, query.genre, query.dish[0] if query.dish else None):
            text = (raw or "").strip()
            if text and text not in parts:
                parts.append(text)
        term = " ".join(parts)
        lang = client.api_language(query.locale)
        target = max(1, int(query.limit or 20))
        pages = max(1, int(query.pages or 1))
        start_page = max(1, int(query.start_page or 1))

        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        for page in range(start_page, start_page + pages):
            data = client.search(term, language=lang, page=page, limit=min(target, 50), opener=self._opener)
            items = data.get("result") or []
            if not items:
                break
            for item in items:
                if not isinstance(item, dict):
                    continue
                row = _normalize_venue(item, query.locale)
                if not row.get("name"):
                    continue
                key = row.get("id") or row.get("google_place_id") or row.get("url") or row["name"]
                if key in seen:
                    continue
                seen.add(key)
                rows.append(row)
                if len(rows) >= target:
                    return rows
            if not data.get("hasMore"):
                break
        return rows

    def detail(self, url: str, locale: str = "tw", *, place_id: str | None = None) -> dict[str, Any]:
        if place_id:
            preview, ok = optional(
                lambda: client.restaurant_card_preview(place_id, language=client.api_language(locale), opener=self._opener),
                None,
            )
            if ok and isinstance(preview, dict) and preview.get("name"):
                return _normalize_venue(preview, locale)
        parsed = client.parse_booking_url(url)
        if not parsed:
            raise ValueError(f"Unsupported inline.app URL: {url!r}")
        company_id, branch_id = parsed
        target = booking_link(url, locale)
        info: dict[str, Any] = {
            "provider": "inline",
            "id": f"{company_id}/{branch_id}",
            "provider_id": f"inline:{company_id}/{branch_id}",
            "company_id": company_id,
            "branch_id": branch_id,
            "url": target,
            "booking_url": target,
            "form_url": target,
        }
        meta, ok = optional(lambda: client.page_metadata(company_id, branch_id, opener=self._opener), None)
        if ok and isinstance(meta, dict):
            for key in ("name", "description", "photo_url"):
                if meta.get(key):
                    info[key] = meta[key]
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
        url = venue.get("url") or venue.get("booking_url") or ""
        place_id = venue.get("google_place_id") or venue.get("place_id")
        return {**self.detail(url, locale, place_id=place_id), **venue}

    def gallery(self, venue: dict[str, Any], locale: str = "tw", *, categories=(1, 3, 4)) -> dict[str, Any]:
        url = venue.get("url") or venue.get("booking_url") or ""
        if isinstance(venue.get("photos"), list) and venue["photos"]:
            photos = [p for p in venue["photos"] if isinstance(p, str) and p]
            menu_photos = [p for p in (venue.get("menu_photos") or []) if isinstance(p, str) and p]
            out: dict[str, Any] = {"provider": "inline", "url": url, "photos": photos, "count": len(photos)}
            if menu_photos:
                out["menu_photos"] = menu_photos
            return out
        place_id = venue.get("google_place_id") or venue.get("place_id")
        info = self.detail(url, locale, place_id=place_id)
        photos = list(info.get("photos") or ([info["photo_url"]] if info.get("photo_url") else []))
        out = {"provider": "inline", "url": info.get("url") or url, "photos": photos, "count": len(photos)}
        if info.get("menu_photos"):
            out["menu_photos"] = list(info["menu_photos"])
        return out

    def availability_slots(self, url: str, date: str, people: int = 2, locale: str = "tw") -> list[dict[str, Any]]:
        parsed = client.parse_booking_url(url)
        if not parsed:
            return []
        company_id, branch_id = parsed
        ts_data, ts_ok = optional(
            lambda: client.bookable_timeslots(branch_id, date, people=people, opener=self._opener),
            None,
        )
        if ts_ok and isinstance(ts_data, dict):
            slots = client.parse_bookable_timeslots(ts_data, date=date, people=people)
            if slots:
                return slots
        data, ok = optional(lambda: client.booking_capacities(company_id, branch_id, opener=self._opener), None)
        if not ok or not isinstance(data, dict):
            return []
        return client.parse_capacities(data, date=date)


def create_catalog() -> InlineCatalog:
    """Factory called by ``providers.registry``."""
    return InlineCatalog()

"""Read-only Eatigo adapter covering Singapore (SG), Hong Kong (HK), and Thailand (TH).

Backed by Eatigo's pure v2 JSON API (``/v2/eatigo/restaurant``,
``/v2/eatigo/restaurant/{bid}``, ``/v2/eatigo/restaurant/{bid}/menu-items``,
``/v2/eatigo/product/{pid}/comments``). It never submits, edits, or cancels bookings.
"""

from __future__ import annotations

from dataclasses import replace
import re
from typing import Any
from functools import partial

from tabetai.domain.review_integrity import audit as audit_reviews
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters import day_times
from tabetai.providers.adapters.list_workflow import (
    BY_RATING, collect, genre_mark, known_menu, limit, order, ranked, target_of,
)
from tabetai.providers.adapters.review_list import ReviewList
from tabetai.providers.clients import listing
from tabetai.providers.clients import eatigo as client
from tabetai.providers.transport.cooldown import optional

_PAGE_SIZE = 21
# Verified against kS2_wxrr.js (5-icon scale) and live sortby=price_high on 2026-12-30.
_PRICE_SYMBOLS = {1: "$", 2: "$$", 3: "$$$", 4: "$$$$", 5: "$$$$$"}


def restaurant_id(value: str | None) -> str | None:
    """Return the Eatigo branch id extracted from ``value``."""
    return client.restaurant_id(value)


def booking_link(value: str | None, locale: str = "en") -> str | None:
    """Return the canonical HTTPS Eatigo branch URL."""
    ident = client.restaurant_id(value)
    return client.restaurant_url(ident, locale=locale) if ident else None


def _price(row: dict[str, Any]) -> str | None:
    band = row.get("avg_price_range")
    if isinstance(band, int) and band in _PRICE_SYMBOLS:
        return _PRICE_SYMBOLS[band]
    return None


def _geo(row: dict[str, Any]) -> dict[str, float] | None:
    lat, lng = row.get("lat"), row.get("lng")
    if isinstance(lat, (int, float)) and isinstance(lng, (int, float)):
        return {"lat": float(lat), "lng": float(lng)}
    return None


def _categories(row: dict[str, Any]) -> list[str]:
    names: list[str] = []
    for key in ("main_cuisine", "cuisine_tags"):
        items = row.get(key)
        if not isinstance(items, list):
            continue
        for item in items:
            name = item.get("name") if isinstance(item, dict) else item
            if isinstance(name, str) and name.strip() and name.strip() not in names:
                names.append(name.strip())
    if not names and isinstance(row.get("tags"), list):
        for item in row["tags"]:
            if isinstance(item, dict) and item.get("group_type_id") not in (None, 9):
                continue
            name = item.get("name") if isinstance(item, dict) else item
            if isinstance(name, str) and name.strip() and name.strip() not in names:
                names.append(name.strip())
    return names


_DAY_SHORT = {
    "monday": "Mon",
    "tuesday": "Tue",
    "wednesday": "Wed",
    "thursday": "Thu",
    "friday": "Fri",
    "saturday": "Sat",
    "sunday": "Sun",
}


_GLUED_CITY_RE = re.compile(r"^(Hong Kong|Singapore|Bangkok|Pattaya|Chiang Mai|Phuket)(?=[0-9A-Za-z])")


def _clean_address(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = _GLUED_CITY_RE.sub(r"\1, ", value.strip())
    parts = [part.strip() for part in text.split(",") if part.strip()]
    # Collapse consecutive exact duplicates such as "..., Hong Kong, Hong Kong".
    deduped: list[str] = []
    for part in parts:
        if deduped and deduped[-1].casefold() == part.casefold():
            continue
        deduped.append(part)
    return ", ".join(deduped) or None


def _hours(row: dict[str, Any]) -> str | None:
    raw = row.get("opening_hours")
    if not isinstance(raw, str) or not raw.strip():
        return None
    lines: list[str] = []
    for line in raw.splitlines():
        text = line.strip()
        if not text:
            continue
        head, sep, rest = text.partition(":")
        if sep and head.strip().casefold() in _DAY_SHORT:
            text = f"{_DAY_SHORT[head.strip().casefold()]} {rest.strip()}"
        lines.append(text)
    return " / ".join(lines) or None


def _normalize_review(item: dict[str, Any]) -> dict[str, Any]:
    author = item.get("rated_by")
    return {
        "id": item.get("id"),
        "rating": client.parse_rating(item.get("rating")),
        "author": author.strip() or None if isinstance(author, str) else author,
        "created_at": item.get("comment_time"),
        "excerpt": (item.get("description") or "").strip() or None,
    }


def _extract_menu(menu_block: dict[str, Any]) -> dict[str, Any]:
    dishes: list[dict[str, Any]] = []
    photos: list[str] = []
    seen: dict[tuple, dict[str, Any]] = {}

    def add_entry(entry: dict[str, Any], discount: int | None = None) -> None:
        name = entry.get("item") or entry.get("name") or entry.get("title")
        if not isinstance(name, str) or not name.strip():
            return
        label = name.strip()
        original_text = entry.get("original_price")
        discount_text = entry.get("discount_price")
        metadata = {key: entry[key].strip() for key in ("description", "category", "section", "name_original", "currency", "variant")
                    if isinstance(entry.get(key), str) and entry[key].strip()}
        if "category" in metadata and "section" not in metadata:
            metadata["section"] = metadata["category"]
        # The same item can be offered at several discount tiers; a distinct
        # source category, variant, or base price is not the same item.
        key = (label.casefold(), str(original_text), str(entry.get("price")), str(entry.get("variant")),
               metadata.get("section"), metadata.get("description"))
        if key in seen:
            dish = seen[key]
        else:
            dish = {"name": label, **metadata}
            if isinstance(original_text, str) and original_text.strip():
                dish["price_original"] = original_text.strip()
            price_text = original_text or discount_text
            if isinstance(price_text, str) and price_text.strip():
                dish["price_text"] = price_text.strip()
                if match := re.fullmatch(r"([A-Z]{3})\s+[0-9,.]+", price_text.strip()):
                    dish.setdefault("currency", match.group(1))
            price = entry.get("price")
            if isinstance(price, (int, float)) and not isinstance(price, bool) and price >= 0:
                dish["price"] = price
            for field in ("notes", "dietary_labels", "variants", "options"):
                if isinstance(entry.get(field), list):
                    dish["variations" if field == "variants" else field] = entry[field]
            seen[key] = dish
            dishes.append(dish)
        if isinstance(discount_text, str) and discount_text.strip():
            offer = {"name": f"{discount}% discount" if discount is not None else "Discount price",
                     "price_text": discount_text.strip()}
            if dish.get("currency"):
                offer["currency"] = dish["currency"]
            if offer not in dish.setdefault("variations", []):
                dish["variations"].append(offer)
            if "discount_price_text" not in dish:
                dish["discount_price_text"] = discount_text.strip()
                dish["discounted_price_text"] = discount_text.strip()
                if discount is not None:
                    dish["discount_percent"] = discount
        photo = client.photo_url(entry.get("image") or entry.get("photo"))
        if photo:
            dish.setdefault("photo_url", photo)
            if photo not in photos:
                photos.append(photo)

    if isinstance(menu_block, dict):
        # Eatigo menu-items is keyed by discount percentage ("10", "20", "50", ...).
        # Iterate highest discount first so deduplicated dishes keep the best offer.
        numeric_keys = sorted(
            (k for k in menu_block if isinstance(k, str) and k.isdigit() and isinstance(menu_block[k], list)),
            key=lambda k: int(k),
            reverse=True,
        )
        for k in numeric_keys:
            discount = int(k)
            for entry in menu_block[k]:
                if isinstance(entry, dict):
                    add_entry(entry, discount=discount)
        if not numeric_keys:
            items = menu_block.get("items") or menu_block.get("list") or []
            if isinstance(items, list):
                for entry in items:
                    if isinstance(entry, dict):
                        add_entry(entry)

    return {
        "dishes": dishes,
        "menu": dishes,
        "menu_photos": [],
        "food_photo_urls": photos,
        "menu_status": "partial" if (dishes or photos) else "unavailable",
        "menu_scope": "discount_menu" if dishes else "unavailable",
    }


def _in_market(row: dict[str, Any], market: str | None) -> bool:
    code = (market or "").strip().upper()
    if not code:
        return True
    country = row.get("country_code")
    if isinstance(country, str) and country.strip():
        return country.strip().upper() == code
    if code == "SG":
        # Eatigo region 27 (Singapore) mixes in Johor Bahru / KL (Malaysia) rows.
        area = row.get("area")
        if isinstance(area, str) and area.strip():
            lowered = area.strip().casefold()
            return "singapore" in lowered or "新加坡" in area
    return True


def _normalize_row(row: dict[str, Any], area: str | None = None, locale: str = "en") -> dict[str, Any]:
    ident = str(row.get("bid") or "")
    categories = _categories(row)
    cover = client.photo_url(row.get("cover_image"))
    # Prefer `address` (localized in zh-HK / th-TH) over `locale_address` (often English).
    address = row.get("address") or row.get("locale_address")
    area_text = area or (row.get("area") if isinstance(row.get("area"), str) else None)
    region_tag = row.get("region_tag")
    if not area_text and isinstance(region_tag, dict) and isinstance(region_tag.get("name"), str):
        area_text = region_tag["name"].strip()
    name = row.get("name")
    out: dict[str, Any] = {
        "provider": "eatigo",
        "provider_id": f"eatigo:{ident}" if ident else None,
        "id": ident or None,
        "name": name.strip() if isinstance(name, str) else name,
        "url": client.restaurant_url(ident, locale=locale) if ident else None,
        "rating": client.parse_rating(row.get("ratings")),
        "reviews": row.get("review_count") if isinstance(row.get("review_count"), int) else None,
        "price_range": _price(row),
        "categories": categories,
        "cuisine": categories[0] if categories else None,
        "area_genre": listing.area_genre(area_text, categories),
        "address": _clean_address(address),
        "telephone": None,
        "geo": _geo(row),
        "photo_url": cover,
        "reviews_recent": [],
    }
    google_place_id = row.get("google_place_id")
    if isinstance(google_place_id, str) and google_place_id.strip():
        out["google_place_id"] = google_place_id.strip()
    max_discount = row.get("max_discount_tiers_ratio")
    if isinstance(max_discount, (int, float)) and max_discount > 0:
        out["max_discount_percent"] = int(max_discount)
    return out


def _photo_urls(detail: dict[str, Any]) -> list[str]:
    photos: list[str] = []

    def add(value: Any) -> None:
        cleaned = client.photo_url(value)
        if cleaned and cleaned not in photos:
            photos.append(cleaned)

    add(detail.get("cover_image"))
    images = detail.get("images")
    if isinstance(images, list):
        for item in images:
            add(item)
    return photos


class EatigoCatalog(day_times.KnownLimits, ReviewList):
    """Read-only ``VenueCatalog`` implementation for Eatigo."""

    def __init__(self, *, opener=None):
        self._opener = opener

    detail_has_photos = True

    def restaurant_id(self, url: str) -> str | None:
        return restaurant_id(url)

    def booking_link(self, url: str, locale: str = "en") -> str | None:
        return booking_link(url, locale)

    @staticmethod
    def supports_area(market: str | None, area: str | None) -> bool:
        return bool((area or "").strip()) and client.resolve_region(market, area) is not None

    def listing(self, query: SearchQuery):
        region_id = client.resolve_region(query.market, query.area)
        if region_id is None or not (query.area or "").strip():
            raise ValueError(f"Unsupported Eatigo area: {query.area or query.market}")
        rows = self.search(replace(query, pages=1, sort=None))
        return self.candidates(rows, query, {"eatigo.com", "www.eatigo.com"})

    def search(self, query: SearchQuery) -> list[dict[str, Any]]:
        area = (query.area or "").strip()
        if not area:
            return []
        region_id = client.resolve_region(query.market, area)
        if region_id is None:
            return []
        words = (query.keyword or " ".join(query.dish) or client.cuisine_query(query.genre) or "").strip()
        district = client.district_query(query.market, area)
        base_queries = client.search_queries(words) or [None]
        if district:
            queries = [
                f"{district} {q}".strip() if q and district.casefold() not in q.casefold() else (q or district)
                for q in base_queries
            ]
        else:
            queries = base_queries
        pages = max(1, int(query.pages or 1))
        if query.min_rating is not None or order(query) in BY_RATING:
            pages = max(pages, 2)

        def fetch(text: str | None, page: int) -> list[dict[str, Any]]:
            return client.search_restaurants(
                region_id,
                keyword=text,
                start=(page - 1) * _PAGE_SIZE,
                size=_PAGE_SIZE,
                sort=query.sort,
                min_rating=query.min_rating,
                locale=query.locale,
                opener=self._opener,
            ).get("products") or []

        rows = collect(
            query, queries, fetch,
            lambda item: _normalize_row(item, area, query.locale) if _in_market(item, query.market) else None,
            page_size=_PAGE_SIZE, pages=pages,
        )
        selected = ranked(rows, query)[:limit(query)]
        return [{**row, **genre_mark(query)} for row in selected]

    def detail(
        self,
        url: str,
        locale: str = "en",
        *,
        include_menu: bool = True,
        include_photos: bool = False,
        review_size: int = 10,
        on_details=None,
        include_reviews: bool = True,
    ) -> dict[str, Any]:
        ident = client.restaurant_id(url)
        if not ident:
            raise ValueError("Eatigo detail needs a branch URL or branch id")
        raw_detail = client.branch_detail(ident, locale=locale, opener=self._opener)
        row = _normalize_row(raw_detail, locale=locale)
        row.update(booking_url=row.get("url"), hours=_hours(raw_detail))
        if include_photos:
            row["photos"] = _photo_urls(raw_detail)
            row["hero_photo_urls"] = row["photos"][:5]
        if on_details:
            on_details(dict(row, menu_status="unavailable"))
        failed: list[str] = []

        comments_block: dict[str, Any] = {}
        pid = raw_detail.get("pid")
        if include_reviews and pid is not None:
            loaded_comments, ok = optional(
                lambda: client.comments(pid, start=0, size=review_size, locale=locale, opener=self._opener),
                failed,
            )
            if ok and isinstance(loaded_comments, dict):
                comments_block = loaded_comments

        raw_comments = comments_block.get("comments") if isinstance(comments_block.get("comments"), list) else []
        reviews = [_normalize_review(item) for item in raw_comments if isinstance(item, dict)]
        if audit := audit_reviews([dict(id=r["id"], text=r["excerpt"]) for r in reviews]):
            row["review_integrity"] = {"eatigo": audit}

        total = comments_block.get("total_count")
        avg = client.parse_rating(comments_block.get("avg_rating"))
        row.update({
            "rating": row.get("rating") if row.get("rating") is not None else avg,
            "reviews": int(total) if isinstance(total, (int, float)) else row.get("reviews"),
            "reviews_recent": [item for item in reviews if item.get("excerpt")],
        })
        if on_details:
            on_details(dict(row, menu_status="unavailable"))
        if include_menu:
            loaded_menu, ok = optional(
                lambda: client.menu_items(ident, locale=locale, opener=self._opener),
                failed,
            )
            row.update(_extract_menu(loaded_menu if ok and isinstance(loaded_menu, dict) else {}))
        if failed:
            row["read_failed"] = failed
        return row

    def menu_detail(self, url: str, locale: str = "en") -> dict:
        return self.detail(url, locale, include_reviews=False)

    def menus(self, venue: dict[str, Any], locale: str = "en", info: dict | None = None) -> dict[str, Any]:
        if (known := known_menu(info)) is not None:
            return known
        target = target_of(venue, "url", "id")
        ident = client.restaurant_id(str(target))
        if not ident:
            raise ValueError("Eatigo menus need a branch URL or branch id")
        menu_block = client.menu_items(ident, locale=locale, opener=self._opener)
        return _extract_menu(menu_block)

    progressive_detail = True
    search_shows_times = False
    days_probed = 1

    def day_times(self, venue: dict[str, Any], day: str, people: int) -> tuple[list[str], str | None]:
        """Start times on sale for this party size, or why there are none. A failed read raises."""
        return self.day_answer(venue, day, people)[:2]

    def day_answer(self, venue: dict[str, Any], day: str, people: int) -> tuple[list[str], str | None, str | None]:
        """`day_times`, and the last day on sale when this day comes after it."""
        ident = client.restaurant_id(str(target_of(venue, "url", "id")))
        product = client.branch_detail(ident, opener=self._opener).get("pid") if ident else None
        if not product:
            return [], None, None
        found = client.arrival_times(ident, product, people, opener=self._opener)
        starts = [str(slot.get("slot") or "") for slot in found.get("slots") or [] if isinstance(slot, dict)] if found else []
        if not starts:  # it sells no table of this size on any day
            other = people != 2 and (client.arrival_times(ident, product, 2, opener=self._opener) or {}).get("slots")
            return [], ("party_too_small" if people < 2 else "party_too_large") if other else None, None
        times = sorted({start[11:16] for start in starts if start.startswith(day)})
        last = str(found.get("end_day") or "")[:10]
        self.keep_limits(ident, last=last)
        if times:
            return times, None, None
        return [], "not_open_yet" if last and day > last else "sold_out", last or None

    def seat_reads(self, venue, days, sizes, time=None):
        """One read for each party size. It names every day on sale."""
        ident = client.restaurant_id(str(target_of(venue, "url", "id")))
        product = client.branch_detail(ident, opener=self._opener).get("pid") if ident else None

        def read(size):
            slots = (client.arrival_times(ident, product, size, opener=self._opener) or {}).get("slots") or []
            starts = sorted(str(slot.get("slot") or "") for slot in slots if isinstance(slot, dict))
            return {(day, size): {start[11:16]: None for start in starts if start.startswith(day)} for day in days}
        return [partial(read, size) for size in sizes] if product else []

    def seats(self, page: dict[str, Any], day: str, people: int, clock: str) -> list[str]:
        return self.seats_answer(page, day, people, clock)[0]

    def seats_answer(self, page: dict[str, Any], day: str, people: int, clock: str) -> tuple[list[str], str | None]:
        return self.day_times(page, day, people)[:2]

    def availability_slots(self, venue: dict[str, Any], date: str, people: int = 2, locale: str = "en") -> list[str]:
        return self.day_times(venue, date, people or 2)[0]

    def enrich(
        self,
        venue: dict[str, Any],
        locale: str = "en",
        *,
        include_gallery: bool = True,
        meal: str | None = None,
        menu_mode: str = "always",
        on_details=None,
    ) -> dict[str, Any]:
        target = target_of(venue, "url", "id")
        return self.detail(
            str(target),
            locale,
            include_menu=menu_mode != "never",
            on_details=on_details,
            include_photos=include_gallery,
        )

    def gallery(self, venue: dict[str, Any], locale: str = "en", *, categories=(1, 3, 4)) -> dict[str, Any]:
        target = target_of(venue, "url", "id")
        ident = client.restaurant_id(str(target))
        if not ident:
            raise ValueError("Eatigo gallery needs a branch URL or branch id")
        raw_detail = client.branch_detail(ident, locale=locale, opener=self._opener)
        photos = _photo_urls(raw_detail)
        return {
            "provider": "eatigo",
            "id": ident,
            "url": client.restaurant_url(ident, locale=locale),
            "photos": photos,
            "count": len(photos),
        }


def booking_check(args, *, catalog: EatigoCatalog | None = None) -> dict[str, Any]:
    return day_times.booking_check(args, catalog or EatigoCatalog(), "eatigo")


def create_catalog() -> EatigoCatalog:
    """Factory called by ``providers.registry``."""
    return EatigoCatalog()

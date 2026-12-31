"""Read-only OpenRice adapter backed by signed-out JSON.

This adapter exposes OpenRice through Tabetai's ``VenueCatalog`` interface so
``--provider openrice`` and OpenRice restaurant URLs resolve through
``providers.registry``. It never submits, edits, or cancels bookings.
"""

from __future__ import annotations

from dataclasses import replace
import re
from typing import Any
from urllib.parse import urlsplit
from functools import partial

from tabetai.domain.review_integrity import audit as audit_reviews
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters import day_times
from tabetai.providers.adapters.list_workflow import (
    BY_RATING, collect, genre_mark, known_menu, limit, order, ranked, target_of, with_gallery,
)
from tabetai.providers.adapters.review_list import ReviewList
from tabetai.providers.clients import listing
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
    """The price band. The site writes "$", which next to other places could be read as US dollars."""
    value, band = row.get("priceUI"), row.get("priceRangeId")
    text = value.strip() if isinstance(value, str) else ""
    text = text or (_PRICE_BANDS.get(band) if isinstance(band, int) else None)
    return re.sub(r"(?<![A-Za-z$])\$(?=\d)", "HK$", text) if text else None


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
    """The photo that leads the restaurant's page. The others in the row are from guests."""
    return client.photo_url(row.get("doorPhoto"))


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
        return {"name": row.strip(), "source": "dish_hint"}
    if not isinstance(row, dict):
        return None
    name = row.get("name") or row.get("dishName") or row.get("title")
    if not isinstance(name, str) or not name.strip():
        return None
    item: dict[str, Any] = {"name": name.strip(), "source": "dish_hint"}
    price = row.get("price")
    if isinstance(price, (int, float)) and not isinstance(price, bool) and price > 0:
        item["price"] = price
        item["price_text"] = str(price)
        item["price_currency_status"] = "not_stated"
    elif isinstance(price, str) and price.strip():
        item["price_text"] = price.strip()
        if match := re.fullmatch(r"([A-Z]{3})\s+[0-9,.]+", price.strip()):
            item["currency"] = match.group(1)
    if isinstance(row.get("description"), str) and row["description"].strip():
        item["description"] = row["description"].strip()
    photo = client.photo_url(row.get("photo") or row.get("photoUrl"))
    if photo:
        item["photo_url"] = photo
    for field in ("name_original", "category", "section", "variant", "currency"):
        value = row.get(field)
        if isinstance(value, str) and value.strip():
            item[field] = value.strip()
    for field in ("notes", "dietary_labels", "variations", "options"):
        if isinstance(row.get(field), list):
            item[field] = row[field]
    if item.get("currency"):
        item.pop("price_currency_status", None)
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
            if item:
                item["source"] = "review"
                if item not in dishes:
                    dishes.append(item)
            photo = item.get("photo_url") if item else None
            if photo and photo not in photos:
                photos.append(photo)
    loaded = bool(dishes or photos)
    return {
        "dishes": dishes,
        "menu": dishes,
        "menu_photos": [],
        "food_photo_urls": photos,
        "menu_status": "partial" if loaded else "unavailable",
        "menu_scope": "dish_hints" if loaded else "unavailable",
        "menu_source": "popular_dishes",
        "menu_hints_only": True,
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
        **({"reaction_counts": {"smile": row["scoreSmile"], "cry": row["scoreCry"]}}
           if all(type(row.get(k)) is int and row[k] >= 0 for k in ("scoreSmile", "scoreCry")) else {}),
        "price_range": _price(row),
        "categories": categories,
        "cuisine": categories[0] if categories else None,
        "area_genre": listing.area_genre(area, categories),
        "address": address if isinstance(address, str) else None,
        "telephone": _phone(row),
        "geo": _geo(row),
        "photo_url": photo if _embeddable(photo) else photo,
        "reviews_recent": [],
    }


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


_PAGE = 15


def _times_for(slots, people):
    return sorted({slot["timeSlot"] for slot in slots if not slot.get("isDisabled") and (slot.get("bookableSeats") or 0) >= people})


class OpenRiceCatalog(day_times.KnownLimits, ReviewList):
    """Read-only ``VenueCatalog`` implementation for OpenRice."""

    def __init__(self, *, opener=None):
        self._opener = opener
        self._listed = {}
        self._slots = {}  # (restaurant, day): the slots and rules of the last read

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
        self._listed = {}
        if not area:
            return []
        words = (query.keyword or " ".join(query.dish) or client.cuisine_query(query.genre) or "").strip()
        queries = client.search_queries(words) or [None]
        where = client.place_query(area)
        pages = max(1, int(query.pages or 1))
        if query.min_rating is not None or order(query) in BY_RATING:
            pages = max(pages, 3)

        listed = {}

        def fetch(text, page):
            items = client.search(
                what=text, where=where, start=(page - 1) * _PAGE, rows=_PAGE,
                sort=query.sort, locale=query.locale, opener=self._opener,
            ).get("restaurants") or []

            for item in items:
                if item.get("poiId") and _hours(item) and _price(item):
                    listed.setdefault(str(item["poiId"]), item)
            return items

        rows = collect(query, queries, fetch, lambda item: _normalize_row(item, area, query.locale), page_size=_PAGE, pages=pages)
        selected = ranked(rows, query)[:limit(query)]
        # Keep only the latest shortlist on this catalog, never in serialized results.
        self._listed = {(query.locale, r["id"]): listed[r["id"]] for r in selected if r["id"] in listed}
        return [{**row, **genre_mark(query)} for row in selected]

    def detail(
        self,
        url: str,
        locale: str = "tw",
        *,
        max_review_pages: int = 1,
        per_page: int = 10,
        include_menu: bool = True,
        _listed: dict | None = None,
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
            if _listed and str(_listed.get("poiId")) == str(ident):
                listed = {"restaurants": [_listed]}
            else:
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
        records = [dict(id=r.get("reviewId"), text=client.plain(r.get("body") or "")) for r in raw_reviews]
        if audit := audit_reviews(records):
            row["review_integrity"] = {"openrice": audit}
        row.update({
            "hours": _hours(poi),
            "reviews_recent": [item for item in reviews if item.get("excerpt")],
            "photo_url": _cover(poi) or row.get("photo_url"),
        })
        if include_menu:
            row.update(_menu_fields(poi, raw_reviews))
        return row

    search_shows_times = False
    days_probed = 1  # each day is a search

    def day_times(self, venue: dict[str, Any], day: str, people: int) -> tuple[list[str], str | None]:
        """Start times on sale for this party, or why there are none. A failed read raises."""
        return self.day_answer(venue, day, people)[:2]

    def day_answer(self, venue: dict[str, Any], day: str, people: int) -> tuple[list[str], str | None, str | None]:
        """`day_times`, and the last day on sale when this day comes after it."""
        target = str(target_of(venue, "url", "id"))
        ident = client.restaurant_id(target)
        if not ident:
            return [], None, None

        def listed(name, **when):
            rows = client.search(what=name, rows=15, opener=self._opener, **when)["restaurants"]
            return next((row for row in rows if str(row.get("poiId")) == ident), None)

        # A search for a day leaves out some places without a table. The plain one tells whether it takes bookings.
        dated = row = None
        if name := venue.get("name") or client.name_hint(target):
            dated = listed(name, day=day, people=people)
            row = dated or listed(name)
        if not row:  # the words of a link are not always the name
            poi = client.restaurant(ident, opener=self._opener)
            if name := poi.get("nameUI") or poi.get("name"):
                dated = listed(name, day=day, people=people)
                row = dated or listed(name)
        if not row:
            return [], None, None
        widget = row.get("tmBookingWidget")
        if not widget:
            return [], "no_online_booking", None
        # The site lists times even for a party or a day that it does not take.
        rules = widget.get("poiBookingInfo") or {}
        self.keep_limits(ident, rules.get("minSeatPerBook"), rules.get("maxSeatPerBook"), rules.get("maxBookingDate"))
        if why := day_times.outside_limits(people, rules.get("minSeatPerBook"), rules.get("maxSeatPerBook")):
            return [], why, None
        if day > (rules.get("maxBookingDate") or day):
            return [], "not_open_yet", rules["maxBookingDate"]
        slots = widget.get("timeSlots") or [] if dated else []
        self._slots[ident, day] = slots, rules
        times = _times_for(slots, people)
        return times, "sold_out" if slots and not times else None, None

    def seat_reads(self, venue, days, sizes, time=None):
        """One search for each day of a week. Every slot tells how many seats it has left, so it answers for each size."""
        ident = client.restaurant_id(str(target_of(venue, "url", "id")))

        def read(day):
            self.day_answer(venue, day, sizes[0])
            if not (told := self._slots.get((ident, day))):
                return {}  # left out of the search of that day
            slots, rules = told
            return {(day, size): {} if day_times.outside_limits(size, rules.get("minSeatPerBook"), rules.get("maxSeatPerBook"))
                    else dict.fromkeys(_times_for(slots, size)) for size in sizes} if slots else {}
        return [partial(read, day) for day in days[:7]]

    def seats(self, page: dict[str, Any], day: str, people: int, clock: str) -> list[str]:
        return self.seats_answer(page, day, people, clock)[0]

    def seats_answer(self, page: dict[str, Any], day: str, people: int, clock: str) -> tuple[list[str], str | None]:
        return self.day_times(page, day, people)[:2]

    def availability_slots(self, venue: dict[str, Any], date: str, people: int = 2, locale: str = "tw") -> list[str]:
        return self.day_times(venue, date, people or 2)[0]

    @staticmethod
    def area_scope(area: str | None) -> str | None:
        """The host may choose here too. No regional food is on file for this scope."""
        return f"openrice/{area}" if area else None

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
        if not target:
            raise ValueError("OpenRice menus need a restaurant URL or restaurant id")
        listed = self._listed.get((locale, client.restaurant_id(str(target))))
        detail = self.detail(str(target), locale, include_menu=True, _listed=listed)
        return {
            "dishes": detail.get("dishes") or [],
            "menu": detail.get("menu") or [],
            "menu_photos": detail.get("menu_photos") or [],
            "menu_status": detail.get("menu_status") or "unavailable",
            "food_photo_urls": detail.get("food_photo_urls") or [],
            **{k: detail[k] for k in ("menu_scope", "menu_source", "menu_hints_only") if k in detail},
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
        target = target_of(venue, "url", "id")
        detail = self.detail(str(target), locale, include_menu=menu_mode != "never")
        return with_gallery(self, detail, locale, include_gallery)

    def gallery(self, venue: dict[str, Any], locale: str = "tw", *, categories=(1, 3, 4)) -> dict[str, Any]:
        target = target_of(venue, "url", "id")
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


def booking_check(args, *, catalog: OpenRiceCatalog | None = None) -> dict[str, Any]:
    return day_times.booking_check(args, catalog or OpenRiceCatalog(), "openrice")


def create_catalog() -> OpenRiceCatalog:
    """Factory called by ``providers.registry``."""
    return OpenRiceCatalog()

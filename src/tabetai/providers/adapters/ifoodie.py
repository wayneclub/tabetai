"""Read-only iFoodie adapter backed by the signed-out JSON API.

This adapter exposes iFoodie through Tabetai's ``VenueCatalog`` interface so
``--provider ifoodie`` and iFoodie restaurant URLs resolve through
``providers.registry``. It never submits, edits, or cancels bookings.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from hashlib import sha256
import math
from typing import Any
from urllib.parse import urlsplit

from tabetai.domain.context_evidence import native_locality
from tabetai.domain.review_integrity import audit as audit_reviews
from tabetai.domain.review_capture import sample_capture
from tabetai.domain.review_topics import for_venue as venue_topics
from tabetai.domain.spend import overlaps
from tabetai.domain.named_listing import listing_hint
from tabetai.domain.market_food import BUNDLED, search_word
from tabetai.providers.menu_evidence import taiwan_delivery
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.transport.paired import detail_and_reviews
from tabetai.providers.adapters.list_workflow import collect, limit, order, ranked, target_of, with_gallery
from tabetai.providers.adapters.review_list import ReviewList
from tabetai.providers.clients import ifoodie as client
from tabetai.providers.transport.cooldown import refusal

WEB_BASE = "https://ifoodie.tw"


def restaurant_id(value: str | None) -> str | None:
    """Return the iFoodie restaurant id extracted from ``value``."""
    return client.restaurant_id(value)


def booking_link(value: str | None, locale: str = "tw") -> str | None:
    """Return the canonical HTTPS iFoodie restaurant URL."""
    ident = client.restaurant_id(value)
    return client.restaurant_url(ident) if ident else None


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


def _snippet(row: dict[str, Any]) -> list[dict[str, Any]]:
    checkin = row.get("primary_checkin")
    if isinstance(checkin, dict) and isinstance(checkin.get("message"), str) and checkin.get("message").strip():
        return [_normalize_review(checkin)]
    return []


def _hours_text(value: Any) -> str | None:
    """One line of text, as every other platform gives its hours."""
    days = [str(day).strip() for day in value if day] if isinstance(value, list) else [value] if isinstance(value, str) else []
    return " / ".join(filter(None, days)) or None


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
        "average_price_text": _price(row),
        "categories": [item for item in (row.get("categories") or []) if isinstance(item, str)],
        "address": row.get("address") if isinstance(row.get("address"), str) else None,
        **native_locality("ifoodie", ident, "restaurant.city", city=row.get("city")),
        "telephone": row.get("phone") if isinstance(row.get("phone"), str) and row.get("phone") else None,
        "geo": _geo(row),
        "photo_url": None,  # its photos come from blogs and visitors, not from the restaurant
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


def _dish_name(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    name = value.replace("🌟", "").strip()
    return name or None


def _dish_terms(raw, item):
    """Keep native service limits typed; malformed published terms are not permission."""
    from datetime import date
    from re import fullmatch

    def integer(v):
        return type(v) is int
    def is_day(v):
        if not isinstance(v, str) or not fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", v):
            return False
        try:
            return date.fromisoformat(v).isoformat() == v
        except ValueError:
            return False
    def is_interval(v):
        return (isinstance(v, (list, tuple)) and len(v) == 2
                and all(x is None or is_day(x) for x in v)
                and (not all(v) or v[0] <= v[1]))
    def clock(v):
        return isinstance(v, str) and bool(fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]",v))

    rules = {"min_people": lambda v: integer(v) and v > 0, "max_people": lambda v: integer(v) and v > 0,
             "weekdays": lambda v: isinstance(v,list) and all(integer(i) and 0<=i<=6 for i in v),
             "months": lambda v: isinstance(v,list) and all(integer(i) and 1<=i<=12 for i in v),
             "date_ranges": lambda v: isinstance(v,list) and all(is_interval(i) for i in v),
             "holidays": lambda v: isinstance(v,bool), "non_meal": lambda v: isinstance(v,bool),
             "start_time": clock, "end_time": clock, "meal": lambda v: v in ("lunch","dinner","teatime")}
    for key, valid in rules.items():
        if key not in raw or raw[key] is None:
            continue
        if not valid(raw[key]):
            item["_unresolved_service_terms"] = True
        else:
            item[key] = raw[key]


def _normalize_dish(row: dict[str, Any]) -> dict[str, Any] | None:
    name = _dish_name(row.get("name"))
    if not name:
        return None
    item: dict[str, Any] = {"name": name}
    _dish_terms(row, item)
    price = row.get("price")
    if isinstance(price, (int, float)) and not isinstance(price, bool) and math.isfinite(price) and price > 0:
        amount = int(price) if int(price) == price else price
        item.update(price=amount, price_text=f"TWD {amount}", currency="TWD")
    if isinstance(row.get("photo_url"), str) and (photo := _photo(row["photo_url"])):
        item["photo_url"] = photo
    if isinstance(row.get("sold_out"), bool):
        item["sold_out"] = row["sold_out"]
    if isinstance(row.get("serving"), bool):
        item["serving"] = row["serving"]
    if row["name"] != name:
        item["name_original"] = row["name"]
    native_id = row.get("id")
    if ((type(native_id) is int and native_id > 0)
            or isinstance(native_id, str) and native_id and len(native_id) <= 128
            and native_id == native_id.strip() and native_id.isprintable()):
        item["source_item_id"] = str(native_id)
    if isinstance(row.get("recommend_cnt"), int):
        item["recommend_cnt"] = row["recommend_cnt"]
    return item


def _named_dishes(detail: dict[str, Any]) -> list[dict[str, Any]]:
    names = []
    for value in list(detail.get("dish_names") or []) + list(detail.get("dishes") or []):
        name = _dish_name(value)
        if name and name not in names:
            names.append(name)
    return [{"name": name} for name in names]


def _menu_photo_urls(rows: list[dict[str, Any]]) -> list[str]:
    photos: list[str] = []
    for row in rows:
        url = _photo(row.get("url") or row.get("src"))
        if url and url not in photos:
            photos.append(url)
    return photos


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


_PAGE = 30


class IFoodieCatalog(ReviewList):
    """Read-only ``VenueCatalog`` implementation for iFoodie."""

    def __init__(self, *, opener=None):
        self._opener = opener

    def restaurant_id(self, url: str) -> str | None:
        return restaurant_id(url)

    def booking_link(self, url: str, locale: str = "tw") -> str | None:
        return booking_link(url, locale)

    def context_directory_page(self, query):
        """One native explore page, including an original category if requested."""
        city, district = client.resolve_place(query.area or "")
        if query.market != "TW" or not city:
            raise ValueError("Unsupported Taiwan area")
        word = search_word(query.genre, "TW") if query.genre else None
        result = client.explore(city=city, area=district, query=word, sort="popular",
                                limit=_PAGE, offset=0, price_level=client.price_level(query.budget_max),
                                opener=self._opener)
        return [_normalize_row(raw) for raw in (result.get("restaurants") or [])[:_PAGE]]

    def context_lead_detail(self, row, locale):
        return self.detail(row["url"], locale, include_reviews=False, include_menu=False)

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
        words = (query.keyword or " ".join(query.dish) or search_word(query.genre, "TW") or "").strip()
        queries = client.search_queries(words) or [None]
        sort = client.api_sort(query.sort) or (None if words else "popular")
        price = client.price_level(query.budget_max)
        filtered = query.min_rating is not None or query.budget_min is not None or query.budget_max is not None
        pages = max(1, int(query.pages or 1))

        def fetch(text, page):
            offset = (page - 1) * _PAGE
            rows = client.explore(city=city, area=district, query=text, sort=sort, limit=_PAGE,
                                  offset=offset, price_level=price, opener=self._opener).get("restaurants") or []
            # Carry only the query-bound scheduler signal, not raw profile/review text.
            return [{**raw, "_named_listing": listing_hint(text, offset + n, raw.get("dish_names")
                                                           if isinstance(raw.get("dish_names"), list) else [])}
                    for n, raw in enumerate(rows)]

        def normalize(item):
            amount = item.get("avg_price")
            if not overlaps(amount, amount, query.budget_min, query.budget_max):
                return None
            row = _normalize_row(item)
            if item.get("_named_listing"):
                row["_named_listing"] = item["_named_listing"]
            return row

        rows = collect(query, queries, fetch, normalize, page_size=_PAGE, pages=max(pages, 4) if filtered else pages)
        if words and not (query.dish or query.vacancy_date or (query.keyword and query.genre)):
            food = BUNDLED.route_query(words, "TW")
            for row in rows:
                if evidence := taiwan_delivery(row, food):
                    row["food_match"] = evidence
            if not order(query):
                rows.sort(key=lambda row: not row.get("food_match"))
        return ranked(rows, query)[:limit(query)]

    def detail(
        self,
        url: str,
        locale: str = "tw",
        *,
        max_review_pages: int = 1,
        per_page: int = 10,
        include_menu: bool = True,
        menu_images: bool = True,
        include_reviews: bool = True,
        max_dish_pages: int = 10,
    ) -> dict[str, Any]:
        ident = client.restaurant_id(url)
        if not ident:
            raise ValueError("iFoodie detail needs a restaurant URL or restaurant id")
        if include_reviews:
            info, first = detail_and_reviews(
                lambda: client.restaurant(ident, opener=self._opener),
                lambda: client.checkins(ident, limit=per_page, offset=0, opener=self._opener),
            )
        else:
            info, first = client.restaurant(ident, opener=self._opener), []
        reviews: list[dict[str, Any]] = []
        raw_reviews: list[dict[str, Any]] = []
        for page in range(max(1, int(max_review_pages)) if include_reviews else 0):
            batch = first if page == 0 else client.checkins(ident, limit=per_page, offset=page * per_page, opener=self._opener)
            raw_reviews.extend(batch)
            reviews.extend(_normalize_review(row) for row in batch)
            if len(batch) < per_page:
                break
        row = _normalize_row(info)
        verified = bool(row.get("id") and str(row["id"]) == str(ident))
        if capture := sample_capture("ifoodie", reviews, basis="bounded_review_list", branch_verified=verified):
            row["_review_capture"] = [capture]
        if verified and (topics := venue_topics("ifoodie", row, row, reviews)):
            row["review_topics"] = [topics]
        if audit := audit_reviews([dict(id=r.get("id"), text=r.get("excerpt")) for r in reviews]):
            row["review_integrity"] = {"ifoodie": audit}
        row.update({
            "description": info.get("ai_intro") or info.get("ai_long"),
            "hours": _hours_text(info.get("opening_hours_list") or info.get("opening_hours")),
            "reviews_recent": reviews,
            "review_counts_by_rating": info.get("rating_distribution"),
            "photo_url": None,
        })
        if include_menu and verified:
            row.update(self._menu_fields(ident, info, images=menu_images, max_dish_pages=max_dish_pages))
        else:
            row["dishes"] = info.get("dishes") or info.get("dish_names")
        return row

    def named_specialty_page(self, venue, locale):
        """One deferred branch page + its public dish list; no photos or reviews."""
        return self.detail(venue["url"], locale, include_reviews=False, menu_images=False, max_dish_pages=2)

    def menu_detail(self, url: str, locale: str = "tw") -> dict:
        return self.detail(url, locale, include_reviews=False)

    def _menu_fields(self, ident: str, info: dict[str, Any], *, images: bool = True, max_dish_pages: int = 10) -> dict[str, Any]:
        dishes: list[dict[str, Any]] = []
        photos: list[str] = []
        failed = partial = dish_read_failed = False
        with ThreadPoolExecutor(max_workers=1) as executor:
            # The list of menu photos takes about 6 s, and a card being drawn cannot wait for it.
            listed = executor.submit(client.menu_photos, ident, opener=self._opener) if images else None
            try:
                dish_rows = client.dishes(ident, opener=self._opener, max_pages=max_dish_pages)
                partial = getattr(dish_rows, "partial", False)
                for raw in dish_rows:
                    if not (item := _normalize_dish(raw)):
                        continue
                    # Bind only rows delivered by this restaurant's dish endpoint.
                    # Name hints on its profile and snippets never receive this marker.
                    if (item.get("source_item_id") and str(info.get("id") or "") == ident
                            and raw.get("restaurant_id", ident) == ident
                            and raw.get("source") in (None, "recommended_item")
                            and raw.get("channel") in (None, "dine_in")):
                        title = item.get("name_original") or item["name"]
                        item["_native_public_specialty"] = {
                            "branch": ident, "item": item["source_item_id"],
                            "source": "restaurant.dish.name", "title_sha256": sha256(title.encode()).hexdigest(),
                        }
                    dishes.append(item)
            except (OSError, RuntimeError, ValueError) as error:
                if refusal(error)[0]:
                    raise
                failed = dish_read_failed = True
            try:
                photo_rows = listed.result() if listed else []
                partial = partial or getattr(photo_rows, "partial", False)
                photos = _menu_photo_urls(photo_rows)
            except (OSError, RuntimeError, ValueError) as error:
                if refusal(error)[0]:
                    raise
                failed = True
        hints_only = not dishes
        if hints_only:
            dishes = _named_dishes(info)
        menu_url = info.get("menu_url") if isinstance(info.get("menu_url"), str) and info.get("menu_url").startswith("https://") else None
        loaded = bool(dishes or photos or menu_url)
        # Recommended dishes, user photo lists and published name hints are
        # not an exhaustive restaurant menu. Preserve the observed evidence,
        # including when a photo endpoint failed or was explicitly deferred.
        partial = partial or failed or not images or bool(dishes) or bool(menu_url and not photos)
        return {
            "dishes": dishes,
            "menu": dishes,
            **({"menu_hints_only": True} if hints_only and dishes else {}),
            **({"_native_specialty_unreadable": True} if dish_read_failed else {}),
            "menu_photos": photos,
            "menu_url": menu_url,
            "official_menu_url": menu_url,
            "menu_status": ("partial" if partial else "loaded") if loaded else "unavailable",
            "menu_scope": ("dish_hints" if hints_only else "recommended_items") if dishes else
                          "menu_photos" if photos else "menu_link" if menu_url else "unavailable",
            **({"_menu_failed": True} if failed and not loaded else {}),
            **({"_menus_deferred": True} if not images else {}),
        }

    def menus(self, venue: dict[str, Any], locale: str = "tw", info: dict | None = None) -> dict[str, Any]:
        target = (info or {}).get("id") or venue.get("url") or venue.get("id")
        ident = client.restaurant_id(str(target)) if target is not None else None
        if not ident:
            raise ValueError("iFoodie menus need a restaurant URL or restaurant id")
        detail = info if isinstance(info, dict) and info.get("id") == ident else client.restaurant(ident, opener=self._opener)
        return self._menu_fields(ident, detail)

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
        return with_gallery(self, self.detail(str(target), locale, include_menu=menu_mode != "never",
                                               menu_images=menu_mode != "quick"), locale, include_gallery)

    def gallery(self, venue: dict[str, Any], locale: str = "tw", *, categories=(1, 3, 4)) -> dict[str, Any]:
        target = target_of(venue, "url", "id")
        ident = client.restaurant_id(str(target))
        if not ident:
            raise ValueError("iFoodie gallery needs a restaurant URL or restaurant id")
        detail = client.restaurant(ident, opener=self._opener)
        gallery = client.photos(ident, opener=self._opener)
        reviews = client.checkins(ident, limit=20, opener=self._opener)
        photos = _photo_urls(detail, gallery, reviews)
        try:
            menu_photos = _menu_photo_urls(client.menu_photos(ident, opener=self._opener))
        except (OSError, RuntimeError, ValueError) as error:
            if refusal(error)[0]:
                raise
            menu_photos = []
        out = {
            "provider": "ifoodie",
            "id": ident,
            "url": client.restaurant_url(ident, detail.get("name")),
            "photos": photos,
            "count": len(photos),
        }
        if menu_photos:
            out["menu_photos"] = menu_photos
        return out


def create_catalog() -> IFoodieCatalog:
    """Factory called by ``providers.registry``."""
    return IFoodieCatalog()

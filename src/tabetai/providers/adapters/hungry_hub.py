"""Read-only Hungry Hub adapter covering TH, SG, MY, and VN.

Backed by Hungry Hub's pure HTTP JSON APIs:
- ``/api/v5/restaurants/search.json`` for listing, sorting, pagination, and
  cuisine/dining-style/location filtering.
- ``/agents/v1/search_restaurants`` for free-text + price-range search and
  optional availability filtering.
- ``/api/v5/restaurants/{slug}/slug.json`` and ``/{id}.json`` for detail.
- ``/api/v5/restaurant_packages.json?restaurant_id={id}`` for packages, menus,
  and menu photos.
- ``/api/v5/reviews.json?restaurant_id={id}`` for customer reviews.
It never submits, edits, or cancels reservations.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Any

from tabetai.domain.review_integrity import audit as audit_reviews
from tabetai.domain.spend import normalize_price
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters import day_times
from tabetai.providers.adapters.list_workflow import (
    BY_RATING, collect, genre_mark, known_menu, limit, order, ranked, target_of,
)
from tabetai.providers.adapters.review_list import ReviewList
from tabetai.providers.clients import hungry_hub as client
from tabetai.providers.clients import listing
from tabetai.providers.transport.cooldown import optional

_PAGE_SIZE = 20
_PRICE_ASC = frozenset({"price_low", "price_asc", "cheapest"})
_PRICE_DESC = frozenset({"price_high", "price_desc", "expensive"})
_DAY_ORDER = (("mon", "Mon"), ("tue", "Tue"), ("wed", "Wed"), ("thu", "Thu"), ("fri", "Fri"), ("sat", "Sat"), ("sun", "Sun"))


def restaurant_id(value: str | None) -> str | None:
    """Return the Hungry Hub slug or numeric id extracted from ``value``."""
    return client.restaurant_id(value)


def booking_link(value: str | None, locale: str = "en") -> str | None:
    """Return the canonical HTTPS Hungry Hub restaurant URL."""
    return client.restaurant_url(value, locale=locale)


def _attrs(item: dict[str, Any]) -> dict[str, Any]:
    raw = item.get("attributes")
    return raw if isinstance(raw, dict) else item


def _price_info(attrs: dict[str, Any]) -> tuple[str | None, float | None]:
    block = attrs.get("price_and_pricing_type")
    if isinstance(block, dict):
        fmt = block.get("format")
        fmt_text = fmt.strip() if isinstance(fmt, str) and fmt.strip() else None
        # Hungry Hub's integer `amount` truncates decimals (e.g. S$31.67 -> 31);
        # prefer `amount_cents` (exact) or the formatted string.
        cents = block.get("amount_cents")
        currency = str(block.get("currency") or attrs.get("currency_code") or "").upper()
        if isinstance(cents, (int, float)) and cents > 0 and currency != "VND":
            return fmt_text, round(float(cents) / 100.0, 2)
        if fmt_text:
            parsed = client.parse_price_amount(fmt_text)
            if parsed is not None:
                return fmt_text, parsed
        amt = block.get("amount")
        return fmt_text, (float(amt) if isinstance(amt, (int, float)) and amt > 0 else None)
    pp = attrs.get("price_per_person")
    if isinstance(pp, dict):
        fmt = pp.get("format")
        fmt_text = fmt.strip() if isinstance(fmt, str) and fmt.strip() else None
        amount = client.parse_price_amount(fmt_text) or client.parse_price_amount(pp.get("amount"))
        return fmt_text, amount
    price_from = attrs.get("price_from")
    if isinstance(price_from, str) and price_from.strip():
        cleaned = price_from.strip()
        return cleaned, client.parse_price_amount(cleaned)
    return None, None


def _categories(attrs: dict[str, Any]) -> list[str]:
    names: list[str] = []

    def add(value: Any) -> None:
        if isinstance(value, str):
            text = value.strip()
            if text and text not in names:
                names.append(text)

    add(attrs.get("cuisine"))
    add(attrs.get("dining_style"))
    for key in ("cuisines", "dining_styles"):
        items = attrs.get(key)
        if not isinstance(items, list):
            continue
        for entry in items:
            if isinstance(entry, dict):
                add(entry.get("title") or entry.get("name"))
            else:
                add(entry)
    return names


def _hours(attrs: dict[str, Any]) -> str | None:
    weekday = attrs.get("weekday_opening_hours")
    if isinstance(weekday, dict) and weekday:
        parts = []
        for key, label in _DAY_ORDER:
            value = weekday.get(key)
            if isinstance(value, str) and value.strip():
                parts.append(f"{label} {value.strip()}")
        if parts:
            unique = {p.split(" ", 1)[1] for p in parts if " " in p}
            if len(unique) == 1:
                return f"Daily {next(iter(unique))}"
            return " / ".join(parts)
    short = attrs.get("opening_hours_short") or attrs.get("opening_hours")
    return short.strip() if isinstance(short, str) and short.strip() else None


def _normalize_row(item: dict[str, Any], area: str | None = None, locale: str = "en") -> dict[str, Any]:
    attrs = _attrs(item)
    numeric_id = str(item.get("id") or attrs.get("id") or "").strip() or None
    slug = (attrs.get("slug") or "").strip() or None
    ident = slug or numeric_id
    categories = _categories(attrs)
    price_range, price_amount = _price_info(attrs)
    location = attrs.get("location") or attrs.get("area") or attrs.get("city_name") or area
    location = location.strip() if isinstance(location, str) and location.strip() else None
    phone = attrs.get("phone")
    phone = phone.strip() if isinstance(phone, str) and phone.strip() else None
    address = attrs.get("address")
    address = address.strip() if isinstance(address, str) and address.strip() else None
    name = attrs.get("name")
    rating = client.parse_rating(attrs.get("reviews_score") if "reviews_score" in attrs else attrs.get("rating"))
    reviews = listing.count(attrs.get("reviews_count") if "reviews_count" in attrs else attrs.get("review_count"))
    cover = client.photo_url(attrs.get("image_cover_url"))
    row: dict[str, Any] = {
        "provider": "hungry_hub",
        "provider_id": f"hungry_hub:{numeric_id or ident}" if (numeric_id or ident) else None,
        "id": numeric_id or ident,
        "slug": slug,
        "name": name.strip() if isinstance(name, str) else name,
        "url": client.restaurant_url(ident, locale=locale) if ident else None,
        "rating": rating,
        "reviews": reviews,
        "price_range": price_range,
        "categories": categories,
        "cuisine": categories[0] if categories else None,
        "area_genre": listing.area_genre(location, categories),
        "address": address,
        "telephone": phone,
        "geo": listing.point(attrs.get("lat"), attrs.get("lng")),
        "photo_url": cover,
        "reviews_recent": [],
    }
    if price_amount is not None:
        row["price_amount"] = price_amount
        block = attrs.get("price_and_pricing_type")
        if isinstance(block, dict):
            basis = block.get("pricing_type")
            row["price_basis"] = "person" if basis == "per_person" else "group" if basis else "unknown"
            if block.get("currency"):
                row["price_currency"] = str(block["currency"]).upper()
        elif isinstance(attrs.get("price_per_person"), dict):
            row["price_basis"] = "person"
        else:
            row["price_basis"] = "from"
    currency = attrs.get("currency_code")
    if isinstance(currency, str) and currency.strip():
        row["currency"] = currency.strip().upper()
    return row


def _normalize_review(item: dict[str, Any]) -> dict[str, Any]:
    attrs = _attrs(item)
    author = attrs.get("user_name")
    excerpt = attrs.get("review") or attrs.get("title")
    return {
        "id": item.get("id"),
        "rating": client.parse_rating(attrs.get("rating")),
        "author": author.strip() or None if isinstance(author, str) else author,
        "created_at": attrs.get("created_at"),
        "excerpt": excerpt.strip() or None if isinstance(excerpt, str) else None,
    }


def _extract_menu(packages: list[dict[str, Any]]) -> dict[str, Any]:
    dishes: list[dict[str, Any]] = []
    photos: list[str] = []
    food_photos: list[str] = []
    seen: set[tuple] = set()

    def add_photo(value: Any, target: list[str]) -> str | None:
        cleaned = client.photo_url(value)
        if cleaned and cleaned not in target:
            target.append(cleaned)
        return cleaned

    def add_dish(name: Any, *, package: str | None = None, price_text: str | None = None,
                 price: float | None = None, category: str | None = None, photo: Any = None,
                 source: str = "provider_menu", raw: dict | None = None, currency=None, package_id=None) -> None:
        if not isinstance(name, str) or not name.strip():
            return
        label = name.strip()
        raw = raw or {}
        metadata = {key: raw[key].strip() for key in ("description", "name_original", "currency", "variant")
                    if isinstance(raw.get(key), str) and raw[key].strip()}
        key = (label.casefold(), package, package_id, category, price_text, price,
               metadata.get("description"), str(raw.get("variant")), source)
        if key in seen:
            return
        seen.add(key)
        entry: dict[str, Any] = {"name": label, "source": source, **metadata}
        if price_text:
            entry["price_text"] = price_text
        if isinstance(price, (int, float)) and not isinstance(price, bool) and price >= 0:
            entry["price"] = price
        if isinstance(currency, str) and currency:
            entry.setdefault("currency", currency)
        if category:
            entry["category"] = category
            entry["section"] = category
        if package:
            entry["menu"] = package
        if raw.get("id") is not None:
            entry["source_item_id"] = str(raw["id"])
        for field in ("notes", "dietary_labels", "variations", "options"):
            if isinstance(raw.get(field), list):
                entry[field] = raw[field]
        img = add_photo(photo, food_photos)
        if img:
            entry["photo_url"] = img
        dishes.append(entry)

    for pkg in packages:
        attrs = _attrs(pkg)
        pkg_name = attrs.get("name") or attrs.get("name_en")
        pkg_type = attrs.get("type_name")
        price_block = attrs.get("custom_net_price") if isinstance(attrs.get("custom_net_price"), dict) else None
        original = attrs.get("original_price") if isinstance(attrs.get("original_price"), dict) else {}
        if not price_block or not price_block.get("format"):
            price_block = original
        price_text = (price_block.get("format") or "").strip() or None if price_block else None
        price_val = price_block.get("price") if price_block and isinstance(price_block.get("price"), (int, float)) else None
        pkg_cover = add_photo(attrs.get("package_cover_url") or attrs.get("image_cover_url"), food_photos)

        # A priced restaurant package is a reservation offer, not a dish.
        add_dish(pkg_name, package=pkg_name, price_text=price_text, price=price_val, category=pkg_type,
                 photo=pkg_cover, source="section", raw=attrs, currency=price_block.get("currency"),
                 package_id=pkg.get("id"))
        if dishes and dishes[-1].get("name") == pkg_name and dishes[-1].get("source") == "section":
            if isinstance(original.get("format"), str):
                dishes[-1]["price_original"] = original["format"]

        special = attrs.get("special_menus")
        if isinstance(special, list):
            for sm in special:
                if isinstance(sm, dict):
                    add_dish(sm.get("name"), package=pkg_name, category=pkg_name,
                             photo=sm.get("image") or sm.get("photo"), raw=sm, package_id=pkg.get("id"))

        for section_key in ("menu_sections", "group_menu_sections"):
            sections = attrs.get(section_key)
            if not isinstance(sections, list):
                continue
            for section in sections:
                if not isinstance(section, dict):
                    continue
                sec_name = section.get("name") or section.get("title") or pkg_name
                items = section.get("menus") or section.get("items") or []
                if isinstance(items, list):
                    for menu_item in items:
                        if isinstance(menu_item, dict):
                            add_dish(
                                menu_item.get("name") or menu_item.get("title"),
                                package=pkg_name,
                                price_text=menu_item.get("price_format"),
                                price=menu_item.get("price") if isinstance(menu_item.get("price"), (int, float)) else None,
                                category=sec_name,
                                photo=menu_item.get("image") or menu_item.get("photo"), raw=menu_item, package_id=pkg.get("id"),
                            )

        menus = attrs.get("menus")
        if isinstance(menus, dict):
            data = menus.get("data")
            if isinstance(data, dict):
                imgs = data.get("img")
                if isinstance(imgs, list):
                    for img in imgs:
                        add_photo(img, photos)

    return {
        "dishes": dishes,
        "menu": dishes,
        "menu_photos": photos,
        "menu_board_urls": photos,
        "food_photo_urls": food_photos,
        "menu_status": "partial" if (dishes or photos) else "unavailable",
        "menu_scope": "package_menu" if dishes else "menu_photos" if photos else "unavailable",
    }


def _photo_urls(detail_item: dict[str, Any], packages: list[dict[str, Any]] | None = None) -> list[str]:
    photos: list[str] = []

    def add(value: Any) -> None:
        cleaned = client.photo_url(value)
        if cleaned and cleaned not in photos:
            photos.append(cleaned)

    attrs = _attrs(detail_item)
    add(attrs.get("image_cover_url"))
    for pkg in packages or ():
        pa = _attrs(pkg)
        add(pa.get("package_cover_url"))
        add(pa.get("image_cover_url"))
        menus = pa.get("menus")
        if isinstance(menus, dict) and isinstance(menus.get("data"), dict):
            imgs = menus["data"].get("img")
            if isinstance(imgs, list):
                for img in imgs:
                    add(img)
    return photos


def _sort_rows(rows: list[dict[str, Any]], query: SearchQuery) -> list[dict[str, Any]]:
    mode = order(query)
    if mode in _PRICE_ASC:
        return sorted(rows, key=lambda r: (r.get("price_amount") is None, r.get("price_amount") or 0))
    if mode in _PRICE_DESC:
        return sorted(rows, reverse=True, key=lambda r: (r.get("price_amount") is not None, r.get("price_amount") or 0))
    return ranked(rows, query)


def _price_bounds(query: SearchQuery) -> tuple[float | None, float | None]:
    low = query.budget_min if isinstance(query.budget_min, (int, float)) and query.budget_min >= 0 else None
    high = query.budget_max if isinstance(query.budget_max, (int, float)) and query.budget_max > 0 else None
    if high is None and query.meal == "lunch" and isinstance(query.max_lunch_budget, (int, float)) and query.max_lunch_budget > 0:
        high = query.max_lunch_budget
    return low, high


def _in_price_range(row: dict[str, Any], query: SearchQuery) -> bool:
    return normalize_price(row, query.market, provider="hungry_hub").overlaps(*_price_bounds(query))


def _dining_styles(query: SearchQuery, word: str) -> list[int]:
    ids: list[int] = []
    if style := client.dining_style_id(word):
        ids.append(style)
    if query.ayce_food and 1647 not in ids:
        ids.append(1647)
    if query.kid_friendly and 1645 not in ids:
        ids.append(1645)
    return ids


class HungryHubCatalog(ReviewList):
    """Read-only ``VenueCatalog`` implementation for Hungry Hub (TH, SG, MY, VN)."""

    def __init__(self, *, opener=None):
        self._opener = opener
        self._slug_ids: dict[str, tuple[str, str | None]] = {}

    detail_has_photos = True

    def restaurant_id(self, url: str) -> str | None:
        return restaurant_id(url)

    def booking_link(self, url: str, locale: str = "en") -> str | None:
        return booking_link(url, locale)

    @staticmethod
    def supports_area(market: str | None, area: str | None) -> bool:
        return client.resolve_city(market, area) is not None

    def listing(self, query: SearchQuery):
        city = client.resolve_city(query.market, query.area)
        if city is None:
            raise ValueError(f"Unsupported Hungry Hub area: {query.area or query.market}")
        rows = self.search(replace(query, pages=1, sort=None))
        return self.candidates(rows, query, {"hungryhub.com", "www.hungryhub.com", "web.hungryhub.com"})

    def search(self, query: SearchQuery) -> list[dict[str, Any]]:
        city = client.resolve_city(query.market, query.area)
        if city is None:
            return []
        city_id, city_name = city
        raw_words = (query.keyword or " ".join(query.dish) or "").strip()
        genre_word = (query.genre or "").strip()
        filter_word = genre_word or raw_words
        cuisine = client.cuisine_id(filter_word)
        style_ids = _dining_styles(query, filter_word)
        # If the user's keyword is solely a known cuisine or dining style (e.g.
        # "japanese" or "buffet"), filter by ID only instead of sending name_like,
        # which would drop matching venues that omit that word from their name.
        raw_is_exact_filter = bool(
            raw_words
            and not query.dish
            and (client.cuisine_id(raw_words) is not None or client.dining_style_id(raw_words) is not None)
        )
        district = client.district_query(query.market, query.area)
        budget_min, budget_max = _price_bounds(query)

        queries: list[str | None]
        if raw_words and not raw_is_exact_filter:
            queries = client.search_queries(raw_words) or [raw_words]
        elif genre_word and not cuisine and not style_ids:
            queries = client.search_queries(genre_word) or [genre_word]
        else:
            queries = [None]

        pages = max(1, int(query.pages or 1))
        if query.min_rating is not None or budget_min is not None or budget_max is not None or order(query) in BY_RATING | _PRICE_ASC | _PRICE_DESC:
            pages = max(pages, 2)

        def fetch_agent(text: str | None, page: int) -> list[dict[str, Any]]:
            return client.agent_search_restaurants(
                city_name,
                query=text,
                min_price=budget_min,
                max_price=budget_max,
                date=query.vacancy_date,
                time=query.vacancy_time,
                party_size=query.people,
                page=page,
                locale=query.locale,
                opener=self._opener,
            ).get("restaurants") or []

        def fetch(text: str | None, page: int) -> list[dict[str, Any]]:
            # v5/restaurants/search.json requires numeric location_ids for sub-districts;
            # when a neighborhood is specified, route through the official free-text search
            # so district filtering is preserved even alongside cuisine/keyword filters.
            if district:
                base_term = text or (client.cuisine_query(raw_words) if raw_words else client.cuisine_query(genre_word))
                combined = " ".join(part for part in (base_term, district) if part)
                return fetch_agent(combined, page)
            return client.search_restaurants(
                city_id,
                keyword=text,
                cuisine_ids=[cuisine] if cuisine else None,
                dining_style_ids=style_ids or None,
                page=page,
                page_size=_PAGE_SIZE,
                sort=query.sort,
                locale=query.locale,
                opener=self._opener,
            ).get("restaurants") or []

        def normalize(item):
            # Some out-of-range pages return Bangkok defaults even for overseas cities.
            attrs = _attrs(item)
            country = str(attrs.get("country_code") or "").upper()
            expected_market = (query.market or "").upper()
            if expected_market and country and country != expected_market:
                return None
            if attrs.get("city_id") and str(attrs["city_id"]) != str(city_id):
                return None
            row = _normalize_row(item, query.area, query.locale)
            return row if _in_price_range(row, query) else None

        rows = collect(
            query, queries, fetch,
            normalize,
            page_size=_PAGE_SIZE, pages=pages,
        )
        # Fallback: when name_like misses cuisine/area/dish terms, ask the
        # official free-text search endpoint that matches descriptions & areas.
        if not rows and (raw_words or genre_word or district):
            base_term = client.cuisine_query(raw_words) if raw_words else client.cuisine_query(genre_word)
            free_text = " ".join(part for part in (base_term, district) if part)
            rows = collect(
                query,
                [free_text or None],
                fetch_agent,
                normalize,
                page_size=_PAGE_SIZE, pages=1,
            )
        selected = _sort_rows(rows, query)[:limit(query)]
        return [{**row, **genre_mark(query)} for row in selected]

    def by_name(self, query: SearchQuery) -> list[dict[str, Any]]:
        """Places for a name, the nearest name first. It takes half a second, and `search` up to fourteen: that one
        reads every place that has any word of the name."""
        city = client.resolve_city(query.market, query.area)
        if city is None or not query.keyword:
            return []
        found = client.agent_search_restaurants(city[1], query=query.keyword, locale=query.locale, opener=self._opener)
        rows = [item for item in found.get("restaurants") or [] if str(_attrs(item).get("city_id") or city[0]) == str(city[0])]
        return [_normalize_row(item, query.area, query.locale) for item in rows][:limit(query)]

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
            raise ValueError("Hungry Hub detail needs a restaurant URL, slug, or id")
        raw_detail = client.restaurant_detail(ident, locale=locale, opener=self._opener)
        attrs = _attrs(raw_detail)
        numeric_id = str(raw_detail.get("id") or attrs.get("id") or "").strip() or None
        slug = (attrs.get("slug") or "").strip() or None
        if numeric_id and numeric_id.isdigit() and slug:
            self._slug_ids[slug] = (numeric_id, slug)
        row = _normalize_row(raw_detail, locale=locale)
        row.update(booking_url=row.get("url"), hours=_hours(attrs))
        if on_details:
            on_details(dict(row, menu_status="unavailable"))
        failed: list[str] = []

        reviews: list[dict[str, Any]] = []
        total_reviews = None
        avg_rating = None
        if include_reviews and numeric_id:
            loaded_reviews, ok = optional(
                lambda: client.restaurant_reviews(
                    numeric_id, page=1, page_size=review_size, locale=locale, opener=self._opener,
                ),
                {},
            )
            if ok and isinstance(loaded_reviews, dict):
                raw_list = loaded_reviews.get("reviews") or []
                reviews = [_normalize_review(item) for item in raw_list if isinstance(item, dict)]
                total_reviews = loaded_reviews.get("total")
                avg_rating = client.parse_rating(loaded_reviews.get("average"))
            elif not ok:
                failed.append("reviews")

        if audit := audit_reviews([dict(id=r["id"], text=r["excerpt"]) for r in reviews]):
            row["review_integrity"] = {"hungry_hub": audit}
        row.update({
            "rating": row.get("rating") if row.get("rating") is not None else avg_rating,
            "reviews": int(total_reviews) if isinstance(total_reviews, (int, float)) else row.get("reviews"),
            "reviews_recent": [item for item in reviews if item.get("excerpt")],
        })
        if on_details:
            on_details(dict(row, menu_status="unavailable"))
        packages: list[dict[str, Any]] = []
        if numeric_id and (include_menu or include_photos):
            loaded_pkgs, ok = optional(
                lambda: client.restaurant_packages(numeric_id, locale=locale, opener=self._opener),
                [],
            )
            if ok and isinstance(loaded_pkgs, list):
                packages = loaded_pkgs
            elif not ok:
                failed.append("packages")

        if include_photos:
            row["photos"] = _photo_urls(raw_detail, packages)
            row["hero_photo_urls"] = row["photos"][:5]
        if include_menu:
            row.update(_extract_menu(packages))
            if "packages" in failed:
                row["_menu_failed"] = True
        if failed:
            row["read_failed"] = failed
        return row

    def menu_detail(self, url: str, locale: str = "en") -> dict:
        return self.detail(url, locale, include_reviews=False)

    def menus(self, venue: dict[str, Any], locale: str = "en", info: dict | None = None) -> dict[str, Any]:
        if (known := known_menu(info, "food_photo_urls", "menu_board_urls")) is not None:
            return dict(known, **{k: info[k] for k in ("menu_scope", "menu_source") if k in info})
        numeric_id = venue.get("id")
        if not (isinstance(numeric_id, (str, int)) and str(numeric_id).isdigit()):
            target = target_of(venue, "url", "slug", "id")
            numeric_id, _ = self._resolve_numeric_and_slug(target, locale=locale)
        packages = client.restaurant_packages(str(numeric_id), locale=locale, opener=self._opener)
        return _extract_menu(packages)

    progressive_detail = True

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
        target = target_of(venue, "url", "slug", "id")
        return self.detail(
            str(target),
            locale,
            include_menu=menu_mode != "never",
            on_details=on_details,
            include_photos=include_gallery,
        )

    def gallery(self, venue: dict[str, Any], locale: str = "en", *, categories=(1, 3, 4)) -> dict[str, Any]:
        target = target_of(venue, "url", "slug", "id")
        raw_detail = client.restaurant_detail(str(target), locale=locale, opener=self._opener)
        numeric_id = str(raw_detail.get("id") or "").strip() or None
        slug = (_attrs(raw_detail).get("slug") or "").strip() or None
        if numeric_id and numeric_id.isdigit() and slug:
            self._slug_ids[slug] = (numeric_id, slug)
        packages: list[dict[str, Any]] = []
        if numeric_id:
            packages = client.restaurant_packages(numeric_id, locale=locale, opener=self._opener)
        photos = _photo_urls(raw_detail, packages)
        ident = slug or numeric_id
        return {
            "provider": "hungry_hub",
            "id": str(numeric_id or slug),
            "url": client.restaurant_url(str(ident), locale=locale),
            "photos": photos,
            "count": len(photos),
        }

    def _resolve_numeric_and_slug(self, target: str | int, locale: str = "en") -> tuple[str, str | None]:
        raw = str(target).strip()
        if raw.isdigit():
            return raw, None
        parsed = client.restaurant_id(raw) or raw
        if parsed.isdigit():
            return parsed, None
        cached = self._slug_ids.get(parsed)
        if cached is not None:
            return cached
        detail = client.restaurant_detail(parsed, locale=locale, opener=self._opener)
        numeric_id = str(detail.get("id") or "").strip()
        if not numeric_id.isdigit():
            raise ValueError(f"Could not resolve Hungry Hub numeric restaurant id for {raw}")
        slug = (_attrs(detail).get("slug") or "").strip() or parsed
        resolved = (numeric_id, slug)
        self._slug_ids[parsed] = resolved
        self._slug_ids[slug] = resolved
        return resolved

    def availability_slots(
        self,
        venue: dict[str, Any],
        date: str,
        people: int = 2,
        locale: str = "en",
    ) -> list[str]:
        """Return sorted available HH:MM time slots for ``date`` and ``people``."""
        target = venue.get("id") if str(venue.get("id") or "").isdigit() else target_of(venue, "url", "slug", "id")
        numeric_id, _ = self._resolve_numeric_and_slug(target, locale=locale)
        payload = client.get_availability(
            numeric_id,
            date,
            people or 2,
            days=1,
            locale=locale,
            opener=self._opener,
        )
        times = payload.get("times") if isinstance(payload.get("times"), list) else []
        return sorted({
            str(entry["time"]).strip()
            for entry in times
            if isinstance(entry, dict) and entry.get("status") == "available" and entry.get("time")
        })

    def availability_days(
        self,
        venue: dict[str, Any],
        date: str,
        people: int = 2,
        days: int = 7,
        locale: str = "en",
    ) -> list[dict[str, Any]]:
        """Return per-day availability entries over ``2..20`` days starting at ``date``."""
        target = venue.get("id") if str(venue.get("id") or "").isdigit() else target_of(venue, "url", "slug", "id")
        numeric_id, _ = self._resolve_numeric_and_slug(target, locale=locale)
        payload = client.get_availability(
            numeric_id,
            date,
            people or 2,
            days=max(2, min(20, int(days or 7))),
            locale=locale,
            opener=self._opener,
        )
        dates = payload.get("dates") if isinstance(payload.get("dates"), list) else []
        return [entry for entry in dates if isinstance(entry, dict) and entry.get("date")]


_CARD_PAYMENT_MODES = frozenset({"prepaid", "card_preauthorization", "may_require_prepayment"})


def _normalize_booking_plan(pkg: dict[str, Any]) -> dict[str, Any]:
    payment = str(pkg.get("payment") or "").strip().lower() or None
    price_text = pkg.get("price")
    price_text = price_text.strip() if isinstance(price_text, str) and price_text.strip() else None
    ident = pkg.get("id")
    plan: dict[str, Any] = {
        "id": ident,
        "plan_id": str(ident) if ident is not None else None,
        "name": pkg.get("name"),
        "type": pkg.get("type"),
        "pricing_type": pkg.get("pricing_type"),
        "price_text": price_text,
        "price": client.parse_price_amount(price_text),
        "min_party_size": pkg.get("min_party_size"),
        "duration_minutes": pkg.get("duration_minutes"),
        "payment": payment,
        "prepaid": payment == "prepaid",
        "requires_card": payment in _CARD_PAYMENT_MODES if payment else False,
        "booking_url": pkg.get("booking_url"),
    }
    if pkg.get("description"):
        plan["description"] = pkg["description"]
    if pkg.get("special_menu"):
        plan["special_menu"] = pkg["special_menu"]
    return plan


_BANGKOK = timezone(timedelta(hours=7))


def _why_empty(cat, page, number, day, people, listed, locale) -> tuple[str | None, str | None]:
    """Why a day has no time, as a key of `day_times.REASONS`, and the last day on sale when the day comes after it.

    `listed`: the site showed the day's times, all of them taken. It says so for a party that is too large too.
    For a day that it does not sell it answers 502, so its other pages have to tell the reason."""
    def ask(**query):
        return optional(lambda: client.get_availability(number, day, locale=locale, opener=cat._opener, **query), {})[0]

    if listed:
        return day_times.other_party(people, lambda two: any(
            one.get("status") == "available" for one in ask(party_size=two, days=1).get("times") or [])) or "sold_out", None
    page, _ = optional(lambda: _attrs(client.restaurant_detail(page, locale=locale, opener=cat._opener)), {})
    if page.get("allow_booking") is False:
        return "no_online_booking", None
    ends = [str(page["expiry_date"])] if page.get("expiry_date") else []
    if page.get("days_in_advance"):
        ends.append((datetime.now(_BANGKOK) + timedelta(days=int(page["days_in_advance"]))).strftime("%Y-%m-%d"))
    if ends and day > min(ends):
        return "not_open_yet", min(ends)
    # A full day lists its times. One that is only called full in the list of days has none to sell.
    states = {one.get("date"): one.get("status") for one in ask(party_size=people, days=2).get("dates") or []} if page else {}
    return "no_booking_day" if states.get(day) == "full" else None, None


def booking_check(args, *, catalog: HungryHubCatalog | None = None) -> dict[str, Any]:
    """Pre-check Hungry Hub seat availability, bookable packages, and payment rules (never submits)."""
    from tabetai.domain.values import large_party_feedback

    cat = catalog or HungryHubCatalog()
    url = getattr(args, "url", None)
    raw_id = getattr(args, "id", None) or url
    if not raw_id:
        raise ValueError("booking-check needs --url or --id for Hungry Hub")
    locale = getattr(args, "locale", "tw")
    people = getattr(args, "people", 2) or 2
    wanted = getattr(args, "time", None)
    plan_id = getattr(args, "plan_id", None)
    date = args.date

    # The search of the comparison already knows the number behind the link.
    number = str((getattr(args, "matched", None) or {}).get("provider_id") or "").removeprefix("hungry_hub:")
    numeric_id, slug = (number, None) if number.isdigit() else cat._resolve_numeric_and_slug(raw_id, locale=locale)
    if not slug and isinstance(url, str):
        parsed = client.restaurant_id(url)
        if parsed and not parsed.isdigit():
            slug = parsed
    page_url = client.restaurant_url(slug or numeric_id, locale=locale)

    def packages(clock):
        return optional(lambda: client.get_packages(numeric_id, date, clock, people, locale=locale, opener=cat._opener), [])

    failed: list[str] = []
    with ThreadPoolExecutor(max_workers=1) as pool:  # each answer takes seconds, so both are asked at once
        asked = pool.submit(packages, wanted) if wanted else None
        payload, avail_ok = optional(
            lambda: client.get_availability(numeric_id, date, people, days=1, locale=locale, opener=cat._opener), {})
    raw_times = payload.get("times") if avail_ok and isinstance(payload, dict) and isinstance(payload.get("times"), list) else []
    available_times = sorted({
        str(entry["time"]).strip()
        for entry in raw_times
        if isinstance(entry, dict) and entry.get("status") == "available" and entry.get("time")
    })
    slots = [
        {"time": t, "form_url": page_url}
        for t in available_times
    ]
    matched = next((s for s in slots if s["time"] == wanted), None) if wanted else None

    why, until = (None, None) if available_times else _why_empty(cat, slug or numeric_id, numeric_id, date, people, bool(raw_times), locale)
    if not avail_ok and not why:
        failed.append("availability")  # with a reason, the site refused a day that it does not sell

    plans: list[dict[str, Any]] = []
    query_time = wanted or (available_times[0] if available_times else None)
    if avail_ok and query_time:
        raw_pkgs, ok = asked.result() if asked else packages(query_time)
        if ok and isinstance(raw_pkgs, list):
            plans = [_normalize_booking_plan(pkg) for pkg in raw_pkgs if isinstance(pkg, dict)]
        elif not ok:
            failed.append("packages")

    selected_plan = None
    plan_not_sold = False
    if plan_id is not None and plans:
        selected_plan = next((p for p in plans if str(p.get("id")) == str(plan_id)), None)
        if selected_plan is None:
            plan_not_sold = True

    requires_card = any(p.get("requires_card") for p in plans)
    form_url = (selected_plan or {}).get("booking_url") or (matched or {}).get("form_url") or page_url
    feedback = large_party_feedback(people, slots)

    result: dict[str, Any] = {
        "provider": "hungry_hub",
        "id": slug or numeric_id,
        "numeric_id": numeric_id,
        "date": date,
        "time": wanted,
        "people": people,
        "plan_id": plan_id,
        "slots": slots,
        **day_times.listed(available_times, wanted, why, until),
        **({"slot_available": False} if plan_not_sold else {}),
        "times_source": "hungry_hub_agents_v1" if raw_times else None,
        "form_url": form_url,
        "form": {
            "plans": plans,
            "raw_plan_count": len(plans),
            "requires_card": requires_card,
            "login_required": False,
            "guest_booking_supported": True,
            "note": "Hungry Hub bookings open the package page directly; payment mode is listed per package.",
        },
    }
    if plan_not_sold:
        result["reason"] = "plan_not_sold"
    if feedback:
        result["large_party"] = feedback
    if failed:
        result["read_failed"] = failed
    return result


def create_catalog() -> HungryHubCatalog:
    """Factory called by ``providers.registry``."""
    return HungryHubCatalog()

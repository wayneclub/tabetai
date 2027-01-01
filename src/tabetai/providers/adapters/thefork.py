"""TheFork catalog adapter backed by ``www.thefork.com/api/graphql``.

Supports discovery/recommendation via ``SeoCrossSellRestaurants``, multi-language
via ``Accept-Language``, restaurant details, structured ``aLaCarte`` menus,
official/customer photo galleries, filtering/sorting, and read-only
availability checks. Never submits, changes, or cancels reservations.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from tabetai.domain.seat_days import week_from
from tabetai.domain.venue import SAME_SPOT_M, distance_m, related_names, same_listing, without_accents
from tabetai.providers.adapters import day_times, list_workflow
from tabetai.providers.adapters.review_list import ReviewList
from tabetai.providers.clients import listing, thefork as client
from tabetai.providers.transport.cooldown import optional


def restaurant_id(value: str | None) -> str | None:
    """Return the numeric TheFork restaurant ID extracted from ``value``."""
    return client.restaurant_id(value)


def booking_link(value: str | None, locale: str = "en") -> str | None:
    """Return the canonical HTTPS TheFork restaurant URL."""
    rid = client.restaurant_id(value)
    named = re.search(r"/restaurant/([a-z0-9-]+)-r\d+", value or "")
    return client.restaurant_url(rid, named and named[1]) if rid else None


def _clean_text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.split())
    return cleaned or None


def _extract_photos(photos_data: dict | None, *, include_customer: bool = False) -> list[str]:
    """Return deduplicated HTTPS ``cdn.thefork.com`` photo URLs (shop photos first)."""
    if not isinstance(photos_data, dict):
        return []
    rest = photos_data.get("restaurant") if isinstance(photos_data.get("restaurant"), dict) else photos_data
    seen: set[str] = set()
    urls: list[str] = []

    def add(item: Any) -> None:
        if not isinstance(item, dict):
            return
        src = item.get("src") or item.get("imageUrl")
        if client.is_cdn_photo(src) and src not in seen:
            seen.add(src)
            urls.append(src)

    for item in rest.get("photos") or []:
        add(item)
    if include_customer:
        cust = rest.get("customerPhotos") if isinstance(rest.get("customerPhotos"), dict) else {}
        for item in cust.get("photos") or []:
            add(item)
    return urls


def _menu_money(money):
    """The API amount is in minor units. Do not invent the scale or round precision."""
    if not isinstance(money, dict):
        return None, None, None
    curr = money.get("currency") or {}
    iso = curr.get("isoCurrency") if isinstance(curr, dict) else None
    scale = curr.get("decimalPosition") if isinstance(curr, dict) else None
    raw = money.get("value")
    if (not isinstance(scale, int) or isinstance(scale, bool) or not 0 <= scale <= 6
            or not isinstance(raw, (int, float)) or isinstance(raw, bool)):
        return None, iso, None
    try:
        amount = Decimal(str(raw)).scaleb(-scale)
        if not amount.is_finite() or amount < 0:
            return None, iso, None
    except InvalidOperation:
        return None, iso, None
    if amount == amount.to_integral():
        text = str(int(amount))
    else:
        text = f"{amount:.{scale}f}"
    symbol = client._CURRENCY_SYMBOLS.get(iso or "", f"{iso} " if iso else "")
    return float(amount), iso, symbol + text


def _extract_menu(menu_data: dict | None) -> tuple[list[dict], list[str], int]:
    """Parse ``RestaurantMenuOverview`` into ``(sections, menu_photo_urls, pdf_pages)``."""
    if not isinstance(menu_data, dict):
        return [], [], 0
    rest = menu_data.get("restaurant") if isinstance(menu_data.get("restaurant"), dict) else menu_data
    menu = rest.get("menu") if isinstance(rest.get("menu"), dict) else {}
    alacarte = menu.get("aLaCarte") if isinstance(menu.get("aLaCarte"), dict) else {}
    sections: list[dict] = []
    for sec in alacarte.get("sections") or []:
        if not isinstance(sec, dict):
            continue
        sec_name = _clean_text(sec.get("name")) or ""
        items: list[dict] = []
        for item in sec.get("items") or []:
            if not isinstance(item, dict):
                continue
            name = _clean_text(item.get("name"))
            if not name:
                continue
            amount, currency, price_text = _menu_money(item.get("priceAmount"))
            items.append({
                "id": item.get("id"),
                "name": name,
                "description": _clean_text(item.get("description")),
                "is_main_dish": bool(item.get("isMainDish")),
                "price": amount,
                "currency": currency,
                "price_text": price_text,
            })
        if items:
            sections.append({"name": sec_name, "items": items})

    menu_photos: list[str] = []
    mp_list = ((menu.get("menuPhotos") or {}).get("list")) or []
    for photo in mp_list:
        if (isinstance(photo, dict) and photo.get("__typename") == "RestaurantPhoto"
                and client.is_cdn_photo(photo.get("imageUrl")) and photo["imageUrl"] not in menu_photos):
            menu_photos.append(photo["imageUrl"])

    pdf_pages = sum(
        p["pages"] for p in (rest.get("pdfMenus") or [])
        if isinstance(p, dict) and isinstance(p.get("pages"), int) and not isinstance(p["pages"], bool) and p["pages"] >= 0
    )
    return sections, menu_photos, pdf_pages


def _flatten_dishes(sections: list[dict]) -> list[dict]:
    dishes: list[dict] = []
    for sec in sections:
        sec_name = sec.get("name") or ""
        for item in sec.get("items") or []:
            desc = item.get("description")
            dishes.append({
                "id": item.get("id"),
                "name": item.get("name"),
                "category": sec_name,
                "section": sec_name,
                "name_original": item.get("name"),
                "description": desc,
                "desc": desc,
                "menu_description": desc,
                "price": item.get("price"),
                "currency": item.get("currency"),
                "price_text": item.get("price_text"),
                "is_main_dish": item.get("is_main_dish", False),
            })
    return dishes


def _extract_awards(rest: dict) -> list[str]:
    awards: list[str] = []
    v2 = rest.get("awardsV2") if isinstance(rest.get("awardsV2"), dict) else {}
    michelin = v2.get("michelin") if isinstance(v2.get("michelin"), dict) else None
    if michelin:
        mtype = michelin.get("__typename")
        if mtype == "Star" and michelin.get("stars"):
            awards.append(f"Michelin {michelin['stars']} Star")
        elif mtype == "Bib":
            awards.append("Michelin Bib Gourmand")
        elif mtype == "Guide":
            awards.append("Michelin Guide")
    if isinstance(v2.get("insider"), dict) and v2["insider"].get("isInsider"):
        awards.append("TheFork Insider")
    if isinstance(v2.get("topHost"), dict) and v2["topHost"].get("isTopHost"):
        awards.append("TheFork Top Host")
    top = rest.get("topChart") if isinstance(rest.get("topChart"), dict) else None
    if top and top.get("rank") and isinstance(top.get("location"), dict):
        loc_name = top["location"].get("name")
        if loc_name:
            awards.append(f"#{top['rank']} in {loc_name}")
    return awards


def _format_address(addr: dict | None) -> str | None:
    if not isinstance(addr, dict):
        return None
    street, code, city = (_clean_text(addr.get(k)) for k in ("street", "zipCode", "locality"))
    parts = [street, " ".join(part.strip(" ,") for part in (code, city) if part), _clean_text(addr.get("country"))]
    cleaned = [p.strip(" ,") for p in parts if p and p.strip(" ,")]
    return ", ".join(cleaned) or None


def _city(text):
    """The place without the postcode TheFork puts before it: "75004, Paris"."""
    return re.sub(r"^[\dA-Z -]*\d[\dA-Z -]*,\s*", "", _clean_text(text) or "") or None


def normalize_seo_row(rest: dict) -> dict[str, Any]:
    """Convert one ``SeoCrossSellRestaurants.list[].restaurant`` entry into a Tabetai row."""
    rid = str(rest.get("legacyId") or rest.get("seoId") or rest.get("id") or "")
    slug = rest.get("slug")
    ratings = rest.get("aggregateRatings") if isinstance(rest.get("aggregateRatings"), dict) else {}
    tf = ratings.get("thefork") if isinstance(ratings.get("thefork"), dict) else {}
    rating_val = listing.rating(tf.get("ratingValue"))
    review_count = listing.count(tf.get("reviewCount"))
    avg_money = rest.get("avgPrice") if isinstance(rest.get("avgPrice"), dict) else None
    avg_price, currency = client.money_value(avg_money)
    avg_text = client.format_money(avg_money)
    attrs = rest.get("attributes") if isinstance(rest.get("attributes"), dict) else {}
    geo = rest.get("geolocation") if isinstance(rest.get("geolocation"), dict) else {}
    photo = rest.get("mainPhotoUrl") if client.is_cdn_photo(rest.get("mainPhotoUrl")) else None
    deals = [
        _clean_text(d.get("label") or d.get("description"))
        for d in (attrs.get("deals") or [])
        if isinstance(d, dict) and (d.get("label") or d.get("description"))
    ]
    distinctions = [
        _clean_text(d.get("label"))
        for d in (attrs.get("distinctions") or [])
        if isinstance(d, dict) and d.get("label")
    ]
    return {
        "provider": client.PROVIDER,
        "id": rid,
        "uuid": rest.get("id"),
        "name": _clean_text(rest.get("name")) or "",
        "url": client.restaurant_url(rid, slug),
        "area": _clean_text(attrs.get("formattedShortAddress")),
        "genre": _clean_text(rest.get("servesCuisine")),
        "cuisine": _clean_text(rest.get("servesCuisine")),
        "area_genre": " / ".join(part for part in (_city(attrs.get("formattedShortAddress")),
                                                   _clean_text(rest.get("servesCuisine"))) if part) or None,
        "rating": rating_val,
        "rating_scale": 10.0,
        "rating_source": client.PROVIDER,
        "reviews": review_count,
        "average_price": avg_price,
        "price_min": avg_price,
        "price_max": avg_price,
        "price_text": avg_text,
        "currency": currency,
        "average_price_text": avg_text,
        "address": _format_address(rest.get("address")),
        "geo": listing.point(geo.get("latitude"), geo.get("longitude")),
        "photo_url": photo,
        "hero_photo_urls": [photo] if photo else [],
        "offers": deals,
        "distinctions": distinctions,
    }


def normalize_detail_bundle(rid: str, bundle: dict[str, Any], *, locale: str = "en") -> dict[str, Any]:
    """Convert a detail/menu/photos GraphQL bundle into a normalized Tabetai venue dict."""
    detail_data = bundle.get("RestaurantDetail") or {}
    menu_data = bundle.get("RestaurantMenuOverview") or {}
    photos_data = bundle.get("RestaurantAndDinersPhotos") or {}
    rest = detail_data.get("restaurant") if isinstance(detail_data.get("restaurant"), dict) else {}
    menu_rest = menu_data.get("restaurant") if isinstance(menu_data.get("restaurant"), dict) else {}
    src = rest or menu_rest

    legacy_id = str(src.get("legacyId") or src.get("seoId") or rid)
    slug = src.get("slug")
    canonical_url = client.restaurant_url(legacy_id, slug)
    ratings = rest.get("aggregateRatings") if isinstance(rest.get("aggregateRatings"), dict) else {}
    tf = ratings.get("thefork") if isinstance(ratings.get("thefork"), dict) else {}
    ta = ratings.get("tripadvisor") if isinstance(ratings.get("tripadvisor"), dict) else {}
    avg_money = src.get("avgPrice") if isinstance(src.get("avgPrice"), dict) else None
    avg_price, currency = client.money_value(avg_money)
    avg_text = client.format_money(avg_money)

    geo = rest.get("geolocation") if isinstance(rest.get("geolocation"), dict) else {}
    addr = rest.get("address") if isinstance(rest.get("address"), dict) else {}
    city = rest.get("city") if isinstance(rest.get("city"), dict) else {}
    country = rest.get("country") if isinstance(rest.get("country"), dict) else {}

    sections, menu_photos, pdf_pages = _extract_menu(menu_data)
    dishes = _flatten_dishes(sections)
    menu_raw = menu_rest.get("menu") or {}
    menu_page = menu_raw.get("menuPhotos") or {}
    total_photos = (menu_page.get("pagination") or {}).get("totalCount")
    total_photos = total_photos if isinstance(total_photos, int) and not isinstance(total_photos, bool) and total_photos >= 0 else None
    source_photos = len(menu_page.get("list") or [])
    preset_count = len(menu_raw.get("presetMenus") or [])
    incomplete = bool(pdf_pages or preset_count or total_photos is not None and source_photos < total_photos)
    hero_photos = _extract_photos(photos_data, include_customer=False)
    main_photo = rest.get("mainPhotoUrl") if client.is_cdn_photo(rest.get("mainPhotoUrl")) else None
    if main_photo and main_photo not in hero_photos:
        hero_photos.insert(0, main_photo)

    add_prop = rest.get("additionalProperty") if isinstance(rest.get("additionalProperty"), dict) else {}
    area = _clean_text(city.get("name") or addr.get("locality"))
    genre = _clean_text(src.get("servesCuisine"))
    review_count = listing.count(tf.get("reviewCount"))
    ta_reviews = listing.count(ta.get("reviewCount"))
    geo_point = listing.point(geo.get("latitude"), geo.get("longitude"))
    area_genre = " / ".join(p for p in (area, genre) if p) or None
    info: dict[str, Any] = {
        "provider": client.PROVIDER,
        "id": legacy_id,
        "uuid": src.get("id"),
        "name": _clean_text(src.get("name")) or "",
        "url": canonical_url,
        "booking_url": canonical_url,
        "locale": client.accept_language(locale),
        "area": area,
        "area_genre": area_genre,
        "country": _clean_text(country.get("iso") or addr.get("country")),
        "address": _format_address(addr),
        "telephone": _clean_text(rest.get("phone")),
        "genre": genre,
        "hours": _week(rest.get("openingHours")),
        "style": _clean_text(rest.get("style")),
        "description": _clean_text(rest.get("description")),
        "chef": _clean_text(src.get("chefName")),
        "food_requirements": list(src.get("foodRequirements") or []),
        "geo": geo_point,
        "rating": listing.rating(tf.get("ratingValue")),
        "rating_scale": 10.0,
        "rating_source": client.PROVIDER,
        "reviews": review_count,
        "tripadvisor_rating": listing.rating(ta.get("ratingValue")),
        "tripadvisor_review_count": ta_reviews,
        "average_price": avg_price,
        "price_min": avg_price,
        "price_max": avg_price,
        "price_text": avg_text,
        "currency": currency,
        "average_price_text": avg_text,
        "is_bookable": rest.get("isBookable"),
        "has_stock": rest.get("hasStock"),
        "photo_url": hero_photos[0] if hero_photos else None,
        "hero_photo_urls": hero_photos,
        "menu_sections": sections,
        "dishes": dishes,
        "menu": dishes,
        "menu_status": "partial" if incomplete or menu_photos and not dishes else "loaded" if dishes else "unavailable",
        "menu_scope": "provider_menu" if dishes else "menu_photos" if menu_photos else "menu_link" if pdf_pages or preset_count else "unavailable",
        "menu_board_urls": menu_photos,
        "menu_photos": menu_photos,
        "menu_photo_total": total_photos,
        "menu_photo_offset": source_photos,
        "_menu_photo_overview": client.menu_photo_overview(menu_page) if bundle.get("_confirmed_menu_overview") is True
                                  and str(menu_rest.get("legacyId"))==legacy_id==rid else None,
        "menu_assets_partial": incomplete,
        "pdf_menu_pages": pdf_pages,
        "preset_menu_count": preset_count,
        "awards": _extract_awards(rest),
        "transport": _clean_text(add_prop.get("transport")),
        "access": _clean_text(add_prop.get("transport")),
        "parking": _clean_text(add_prop.get("parking")),
        "additional_info": _clean_text(add_prop.get("additionalInformation")),
    }
    return info


_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _week(text) -> str | None:
    """The hours of the week in English. TheFork writes one line a day from Monday, and "-" for a day off."""
    lines = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    if len(lines) != len(_DAYS):
        return None
    hours = [re.search(r"\d.*", line) for line in lines]
    return " / ".join(f"{day} {found[0] if found else 'closed'}" for day, found in zip(_DAYS, hours)) if any(hours) else None


def _reviews(data, locale: str) -> list[dict[str, Any]]:
    """The newest reviews. The website translates them into English only, so other languages get the guest's own words."""
    rows = []
    for item in ((data or {}).get("restaurantReviewsList") or {}).get("reviews") or []:
        comment = item.get("comment") or {}
        text = _clean_text(client.accept_language(locale).startswith("en") and comment.get("translatedContent") or comment.get("content"))
        if text:
            rows.append({"id": item.get("id"), "rating": listing.rating((item.get("dinerRating") or {}).get("globalRating")),
                         "created_at": (item.get("mealDate") or "")[:10] or None, "excerpt": text[:400], "language": comment.get("language")})
    return rows


def _percent(slot) -> int | None:
    offer = slot.get("bestOffer")
    return offer.get("discountPercentage") if isinstance(offer, dict) else None


def _span(day: str, days) -> int:
    """How many days from `day` the calendar tells about: up to the last one on sale, and a week at least."""
    return max(7, min((date.fromisoformat(max(days)) - date.fromisoformat(day)).days + 1, _ON_SALE.days))


def _without_time(day: str, days) -> str | None:
    """Why no table is on sale on `day`, by the days that have one."""
    if not days or day in days:
        return None
    if day > max(days):  # the site sells about three months, so a day soon after the last one may be full
        return "not_open_yet" if date.fromisoformat(day) - date.today() > _ON_SALE else None
    # Later days have a table, so this one is full. A weekday that never has one is a day without booking.
    weekday, span = date.fromisoformat(day).weekday(), date.fromisoformat(max(days)) - date.fromisoformat(min(days))
    never = span >= timedelta(days=28) and all(date.fromisoformat(one).weekday() != weekday for one in days)
    return "no_booking_day" if never else "sold_out"


_PAGE_SIZE = 20
_STRETCH = 5  # pages that a filtered search reads at once. Paris has its first creperie on the fourth


_ON_SALE = timedelta(days=92)  # how far ahead the site sells
_STATES = {"sold_out": "full", "no_booking_day": "closed"}


class TheForkCatalog(day_times.KnownLimits, ReviewList):
    """Read-only TheFork catalog implementation."""

    accepts_preferences = True
    detail_has_photos = True
    search_shows_times = False
    days_probed = 1

    def __init__(self, thefork_client: client.TheForkClient | None = None):
        self._client = thefork_client or client.TheForkClient()
        self._photos_cache: dict[tuple[str, str], list[str]] = {}
        self._calendars: dict[tuple[str, int], dict[str, int | None]] = {}  # (place, party): each day on sale and its best discount
        self._discounts: dict[tuple[str, str, int], dict[str, int]] = {}  # (place, day, party): the discount of each time

    def restaurant_id(self, value: str | None) -> str | None:
        return client.restaurant_id(value)

    def booking_link(self, value: str | None, locale: str = "en") -> str | None:
        return booking_link(value, locale)

    def supports_area(self, market: str | None, area: str | None) -> bool:
        return client.listed_city(area, market) is not None

    def listing(self, query, locale: str | None = None) -> list[dict[str, Any]]:
        """The places nearest to the city centre. A cuisine or a price leaves few of a page, so it reads up to three."""
        rows, page, last = [], 1, 1
        while page <= min(last, 3):
            found, last = self.listing_page(query, page, locale)
            rows += found
            if len(rows) >= (getattr(query, "limit", None) or 20):
                break
            page += 1
        return client.filter_and_sort_rows(rows, sort=getattr(query, "sort", None), limit=getattr(query, "limit", None))

    def _nearest(self, point, lang, page):
        """One page of 20 and whether more follow. TheFork has no page number: it is told what to leave out."""
        country_id, lat, lon, tz = point
        seen, found = [], []
        for number in range(1, page + 1):  # earlier pages come from the cache
            data = self._client.fetch_seo_list(country_id, lat, lon, locale=lang, timezone=tz, exclude_uuids=list(seen) or None)
            listed = ((data.get("SeoCrossSellRestaurants") or {}).get("seoCrossSellRestaurants") or {}).get("list") or []
            found = [item["restaurant"] for item in listed if isinstance(item, dict) and isinstance(item.get("restaurant"), dict)]
            ids = [rest["id"] for rest in found if rest.get("id")]
            more = len(found) >= _PAGE_SIZE and bool(set(ids) - set(seen))
            seen += ids
            if not more:
                return (found if number == page else []), False
        return found, True

    def listing_page(self, query, page: int = 1, locale: str | None = None) -> tuple[list[dict[str, Any]], int]:
        """One page and the number of the last page known so far."""
        area = getattr(query, "area", None)
        market = getattr(query, "market", None)
        point = client.listed_city(area, market)
        if not point:
            return [], 0
        lang = locale or getattr(query, "locale", None) or "en"
        found, more = self._nearest(point, lang, page)
        rows = [normalize_seo_row(rest) for rest in found]
        min_price = getattr(query, "min_price", None) or getattr(query, "budget_min", None)
        max_price = getattr(query, "max_price", None) or getattr(query, "budget_max", None)
        min_rating = getattr(query, "min_rating", None)
        keyword = getattr(query, "keyword", None)
        cuisine = getattr(query, "genre", None)
        sort = getattr(query, "sort", None)
        return client.filter_and_sort_rows(
            rows,
            keyword=keyword,
            cuisine=cuisine,
            min_price=min_price,
            max_price=max_price,
            min_rating=min_rating,
            sort=sort,
        ), page + more

    def search(self, query) -> list[dict[str, Any]]:
        return self.listing(query)

    def search_page(self, query) -> tuple[list[dict[str, Any]], bool]:
        """The next places of a search on TheFork alone, and whether more follow. A filter leaves few of a page, so it reads several."""
        filtered = any(getattr(query, key, None) for key in ("genre", "keyword", "min_price", "max_price", "budget_min", "budget_max"))
        stretch = _STRETCH if filtered else 1
        first = (max(1, int(query.start_page or 1)) - 1) * stretch + 1
        rows, page, last = [], first, first
        while page <= min(last, first + stretch - 1) and (page == first or len(rows) < (query.limit or _PAGE_SIZE)):
            found, last = self.listing_page(query, page)
            rows += found
            page += 1
        return client.filter_and_sort_rows(rows, sort=query.sort), last >= page

    def detail(self, url: str, locale: str = "en", *, uuid: str | None = None, reviews: bool = True) -> dict[str, Any]:
        """The restaurant's page. With its `uuid` from a list the reviews come in the same request, else in a second one."""
        rid = client.restaurant_id(url)
        if not rid:
            raise ValueError(f"Not a TheFork restaurant URL or ID: {url!r}")
        point = client.resolve_city_point(None, client.market_from_url(url))
        tz = point[3] if point else "Europe/Paris"
        bundle = self._client.fetch_detail_bundle(rid, locale=locale, timezone=tz, **({"uuid": uuid} if uuid and reviews else {}))
        info = normalize_detail_bundle(rid, bundle, locale=locale)
        if reviews and not uuid and info.get("uuid"):
            bundle, _ = optional(lambda: self._client.fetch_reviews(rid, info["uuid"], locale), {})
        if reviews:
            info["reviews_recent"] = _reviews(bundle.get("ReviewsList"), locale)
        if info.get("hero_photo_urls"):
            self._photos_cache[(rid, client.accept_language(locale))] = list(info["hero_photo_urls"])
        return info

    def menu_detail(self, url: str, locale: str = "en") -> dict:
        return self.detail(url, locale, reviews=False)

    def enrich(self, row: dict, locale: str = "en", *, include_gallery: bool = True, menu_mode: str = "always",
               meal: str | None = None) -> dict[str, Any]:
        """The restaurant's page. One request brings its menu and photos, so the options leave nothing out."""
        target = list_workflow.target_of(row, "url", "id")
        info = self.detail(str(target), locale=locale, uuid=row.get("uuid"))
        return {**row, **{k: v for k, v in info.items() if v is not None}}

    def selected_menu(self, venue: dict, locale: str = "en", info: dict | None = None) -> dict:
        """Collect additional explicitly restaurant-owned menu images only after selection."""
        rid = client.restaurant_id(str(venue.get("url") or venue.get("id") or ""))
        data = info or self.detail(str(venue.get("url") or venue.get("id")), locale, reviews=False)
        if not rid or str(data.get("id")) != rid:
            return {}
        photos = list(data.get("menu_photos") or [])
        total, offset = data.get("menu_photo_total"), data.get("menu_photo_offset")
        if not (isinstance(total, int) and isinstance(offset, int) and 0 <= offset < total):
            return {k: data[k] for k in ("menu", "menu_photos", "menu_status", "menu_scope", "menu_board_urls") if k in data}
        # Follow source offsets, not the number of restaurant-owned rows; a
        # page can contain diner uploads that are not a trusted menu source.
        paging_uncertain=False
        for step in range(6):
            if offset >= min(total, 30):
                break
            overview=data.get("_menu_photo_overview") if step==0 and 0<total-offset<=5 else None
            context={"overview":overview} if overview is not None else {}
            result, ok = optional(lambda: self._client.fetch_menu_photos(rid, locale=locale, offset=offset, **context), {})
            raw_result=(result or {}).get("SelectedMenuPhotos") or {}
            if overview is not None and not client.confirmed_menu_photo_tail(rid,offset,overview,raw_result):
                paging_uncertain=True
            restaurant = raw_result.get("restaurant") or {}
            if not ok or str(restaurant.get("legacyId")) != rid:
                break
            page = ((restaurant.get("menu") or {}).get("menuPhotos") or {})
            rows = page.get("list")
            if not isinstance(rows, list) or not rows:
                break
            for row in rows:
                if (isinstance(row, dict) and row.get("__typename") == "RestaurantPhoto"
                        and client.is_cdn_photo(row.get("imageUrl")) and row["imageUrl"] not in photos):
                    photos.append(row["imageUrl"])
            offset += len(rows)
        incomplete = paging_uncertain or offset < total or data.get("pdf_menu_pages") or data.get("preset_menu_count")
        return {"menu": data.get("menu") or [], "menu_photos": photos, "menu_board_urls": photos,
                "menu_photo_total": total, "menu_photo_offset": offset, "menu_assets_partial": bool(incomplete),
                "menu_status": "partial" if incomplete or photos and not data.get("menu") else "loaded" if data.get("menu") else "unavailable",
                "menu_scope": "provider_menu" if data.get("menu") else "menu_photos" if photos else data.get("menu_scope", "unavailable")}

    def gallery(self, row: dict, locale: str = "en") -> list[str]:
        target = list_workflow.target_of(row, "url", "id")
        rid = client.restaurant_id(str(target))
        if not rid:
            return []
        key = (rid, client.accept_language(locale))
        if key in self._photos_cache:
            return list(self._photos_cache[key])
        data = self._client.fetch_photos(rid, locale=locale)
        urls = _extract_photos(data.get("RestaurantAndDinersPhotos"), include_customer=False)
        if urls:
            self._photos_cache[key] = list(urls)
        return urls

    def counterpart(self, place: dict[str, Any], market: str, locale: str = "en") -> dict[str, Any] | None:
        """TheFork's page of a known restaurant. It finds no names, so the places around that spot are compared."""
        point, geo = client.resolve_city_point(None, market), place.get("geo")
        if not point or not geo:
            return None
        found, _ = self._nearest((point[0], geo["lat"], geo["lng"], point[3]), "en", 1)
        rows = list(map(normalize_seo_row, found))
        if row := next((row for row in rows if same_listing(place, row)), None):
            return row
        # A station or a square has no house number, and its pin can be 100 m off. The page has the phone.
        head = without_accents(place["name"]).split()[:1]  # "Prezzo Italian Restaurant London" is "Prezzo - Northumberland Avenue"
        near = [row for row in rows if (distance_m(geo, row.get("geo")) or 0) <= SAME_SPOT_M and without_accents(row["name"]).split()[:1] == head]
        for row in ([row for row in rows if related_names(place, row)] or near)[:1]:
            page = {**row, **self.detail(row["url"], locale, reviews=False), "url": row["url"]}
            if same_listing(place, page):
                return page
        return None

    def day_times(self, venue: dict[str, Any], day: str, people: int) -> tuple[list[str], str | None]:
        """Start times on sale for this party size, or why there are none. A failed read raises."""
        target = str(list_workflow.target_of(venue, "url", "id"))
        rid = client.restaurant_id(target)
        if not rid:
            return [], None
        point = client.resolve_city_point(venue.get("area"), venue.get("country") or client.market_from_url(target))
        found = self._client.fetch_availability(rid, day, people, timezone=point[3] if point else "Europe/Paris")
        slots = (found.get("AvailabilityTimeSlots") or {}).get("availabilityTimeSlots")
        if not isinstance(slots, list):
            raise ValueError(f"TheFork gave no times for {rid}")
        days = {row["date"]: row for row in (found.get("AvailabilityDatesSlots") or {}).get("availabilityDates") or []
                if isinstance(row, dict) and row.get("date")}
        self._calendars[rid, people] = {one: _percent(row) for one, row in days.items()}
        self._discounts[rid, day, people] = {slot["dateTime"][11:16]: percent for slot in slots if isinstance(slot, dict)
                                             and str(slot.get("dateTime") or "").startswith(day) and (percent := _percent(slot))}
        sizes = (found.get("AvailabilityPartySizes") or {}).get("availabilityPartySizes")
        if not sizes and sizes is not None and not days:
            return [], "no_online_booking"  # listed for its reviews only
        if sizes:
            self.keep_limits(rid, min(sizes), max(sizes))
        if sizes and (people not in sizes):
            return [], day_times.outside_limits(people, min(sizes), max(sizes))
        times = sorted({slot["dateTime"][11:16] for slot in slots if isinstance(slot, dict) and slot.get("hasNormalStock")
                        and str(slot.get("dateTime") or "").startswith(day)})
        return times, None if times else _without_time(day, days)

    def calendar(self, venue: dict[str, Any], day: str, people: int) -> dict[str, Any]:
        """What the reads of this party also told about the days from `day` on: the state and the best discount of each
        day, and the discount of each time on the days that were read. Empty without a read. It sends no request."""
        rid = client.restaurant_id(str(list_workflow.target_of(venue, "url", "id")))
        days = self._calendars.get((rid, people)) or {}
        states = {one: "open" if one in days else _STATES.get(_without_time(one, days)) for one in week_from(day, _span(day, days))} if days else {}
        times = {one: self._discounts.get((rid, one, people)) for one in states}
        found = {"day_states": states, "day_offers": {one: days.get(one) for one in states}, "time_offers": times}
        return {key: kept for key, by_day in found.items() if (kept := {one: value for one, value in by_day.items() if value})}

    def seat_reads(self, venue, days, sizes, time=None):
        """One read for all days and sizes."""
        target = str(list_workflow.target_of(venue, "url", "id"))
        rid = client.restaurant_id(target)
        point = client.resolve_city_point(venue.get("area"), venue.get("country") or client.market_from_url(target))

        def read():
            told = self._client.fetch_times(rid, days, sizes, timezone=point[3] if point else "Europe/Paris")
            return {(day, size): {slot["dateTime"][11:16]: _percent(slot) or None for slot in slots if isinstance(slot, dict)
                                  and slot.get("hasNormalStock") and str(slot.get("dateTime") or "").startswith(day)}
                    for (day, size), slots in told.items()}
        return [read] if rid else []

    def seats(self, page: dict[str, Any], day: str, people: int, clock: str) -> list[str]:
        return self.seats_answer(page, day, people, clock)[0]

    def seats_answer(self, page: dict[str, Any], day: str, people: int, clock: str) -> tuple[list[str], str | None]:
        return self.day_times(page, day, people)[:2]

    def availability_slots(self, venue: dict[str, Any], date: str, people: int = 2, locale: str = "en") -> list[str]:
        return self.day_times(venue, date, people or 2)[0]


def create_catalog(thefork_client: client.TheForkClient | None = None) -> TheForkCatalog:
    return TheForkCatalog(thefork_client=thefork_client)


def booking_check(args, *, catalog: TheForkCatalog | None = None) -> dict[str, Any]:
    catalog = catalog or TheForkCatalog()
    checked = day_times.booking_check(args, catalog, client.PROVIDER)
    known = catalog.calendar({"id": checked["id"]}, checked["date"], checked["people"])
    percents = known.pop("time_offers", {}).get(checked["date"], {})
    slots = [{**slot, **({"discount_percent": percents[slot["time"]]} if slot["time"] in percents else {})} for slot in checked["slots"]]
    return {**checked, **known, "slots": slots}

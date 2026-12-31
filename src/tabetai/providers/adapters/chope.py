"""Read-only Chope adapter covering Singapore (SG), Thailand (TH), Indonesia (ID), and China (CN).

Backed by Chope's pure HTTP endpoints:
- ``/{city}-restaurants/category/get_merchant_result`` for search, sorting,
  pagination, and cuisine/location/price/service filtering.
- ``/{city}-restaurants/restaurant/{slug}`` for JSON-LD detail, reviews,
  gallery photos, menu PDFs, Menu Highlights, hours, and booking ``rid``.
- ``/{city}-restaurants/categories/get_times`` for live available time slots.
- ``/{city}-restaurants/categories/get_availability_section`` for seating areas.

It never submits, edits, or cancels reservations.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters import day_times
from tabetai.providers.adapters.list_workflow import (
    BY_RATING, collect, genre_mark, known_menu, limit, order, ranked, target_of,
)
from tabetai.providers.adapters.review_list import ReviewList
from tabetai.providers.clients import chope as client
from tabetai.providers.transport.cooldown import optional

_PAGE_SIZE = 15
_PRICE_DESC = frozenset({"price_high", "price_desc", "expensive"})
_PRICE_ASC = frozenset({"price_low", "price_asc", "cheapest"})


def restaurant_id(value: str | None) -> str | None:
    """Return the Chope restaurant slug extracted from ``value``."""
    return client.restaurant_id(value)


def booking_link(value: str | None, locale: str = "en") -> str | None:
    """Return the canonical HTTPS Chope restaurant URL."""
    city, slug = client.parse_url(value)
    if slug:
        return client.restaurant_url(slug, city=city or "singapore", locale=locale)
    ident = client.restaurant_id(value)
    return client.restaurant_url(ident, city="singapore", locale=locale) if ident else None


def _resolve_city_and_slug(target: str | int, *, market: str | None = None, area: str | None = None) -> tuple[str, str]:
    raw = str(target or "").strip()
    city, slug = client.parse_url(raw)
    if slug:
        return city or client.resolve_city(market, area) or "singapore", slug
    ident = client.restaurant_id(raw)
    if not ident:
        raise ValueError(f"Chope needs a restaurant URL or slug, got: {raw!r}")
    return client.resolve_city(market, area) or "singapore", ident


def _normalize_card(item: dict[str, Any], area: str | None = None, locale: str = "en") -> dict[str, Any]:
    city = item.get("city") or "singapore"
    slug = item.get("slug")
    rid = item.get("rid")
    location = item.get("location") or area
    categories = list(item.get("categories") or [])
    cuisine = categories[0] if categories else None
    area_genre = (
        f"{location} / {cuisine}"
        if location and cuisine
        else (cuisine or location)
    )
    row: dict[str, Any] = {
        "provider": "chope",
        "provider_id": f"chope:{slug or rid}" if (slug or rid) else None,
        "id": slug or rid,
        "slug": slug,
        "rid": rid,
        "booking_url": client.booking_url(rid) if rid else None,
        "name": item.get("name"),
        "url": client.restaurant_url(slug, city=city, locale=locale) if slug else None,
        "rating": item.get("rating"),
        "reviews": item.get("reviews"),
        "price_range": item.get("price_range"),
        "categories": categories,
        "cuisine": cuisine,
        "area_genre": area_genre,
        "address": location,
        "telephone": None,
        "geo": None,
        "photo_url": item.get("photo_url"),
        "reviews_recent": [],
    }
    if item.get("menu_available"):
        row["menu_available"] = True
    if item.get("deal_available"):
        row["deal_available"] = True
    if item.get("highlight"):
        row["highlight"] = item["highlight"]
    if item.get("menu_pdf_url"):
        row["menu_url"] = item["menu_pdf_url"]
        row["menu_links"] = [{"name": "Menu", "url": item["menu_pdf_url"], "type": "pdf"}]
    return row


def _normalize_detail(
    parsed: dict[str, Any],
    *,
    locale: str = "en",
    include_menu: bool = True,
    include_photos: bool = False,
) -> dict[str, Any]:
    city = parsed.get("city") or "singapore"
    slug = parsed.get("slug")
    rid = parsed.get("rid")
    ld = parsed.get("ld_json") if isinstance(parsed.get("ld_json"), dict) else {}

    address_obj = ld.get("address") if isinstance(ld.get("address"), dict) else {}
    raw_address = address_obj.get("streetAddress") or address_obj.get("addressLocality") or parsed.get("address")
    address = client._strip_tags(raw_address) if isinstance(raw_address, str) else None
    address = address or None

    geo_obj = ld.get("geo") if isinstance(ld.get("geo"), dict) else {}
    geo = None
    try:
        lat, lng = float(geo_obj.get("latitude")), float(geo_obj.get("longitude"))
        geo = {"lat": lat, "lng": lng}
    except (TypeError, ValueError):
        geo = parsed.get("geo") if isinstance(parsed.get("geo"), dict) else None

    agg = ld.get("aggregateRating") if isinstance(ld.get("aggregateRating"), dict) else {}
    rating = client.parse_rating(agg.get("ratingValue"))
    reviews_count = None
    try:
        if agg.get("reviewCount") is not None:
            reviews_count = int(agg.get("reviewCount"))
    except (TypeError, ValueError):
        reviews_count = None

    recent_reviews: list[dict[str, Any]] = []
    if isinstance(parsed.get("reviews_recent"), list) and parsed["reviews_recent"]:
        recent_reviews = [r for r in parsed["reviews_recent"] if isinstance(r, dict) and r.get("excerpt")]
    else:
        raw_reviews = ld.get("review")
        if isinstance(raw_reviews, list):
            for r in raw_reviews:
                if not isinstance(r, dict):
                    continue
                author_obj = r.get("author") if isinstance(r.get("author"), dict) else {}
                rating_obj = r.get("reviewRating") if isinstance(r.get("reviewRating"), dict) else {}
                body = (r.get("reviewBody") or r.get("description") or "").strip() or None
                entry = {
                    "rating": client.parse_rating(rating_obj.get("ratingValue")),
                    "author": (author_obj.get("name") or "").strip() or None,
                    "created_at": r.get("datePublished"),
                    "excerpt": body,
                }
                if body or entry["author"]:
                    recent_reviews.append(entry)

    photos = parsed.get("photos") or []
    cover = photos[0] if photos else client.photo_url(ld.get("image"))
    price_range = parsed.get("price_range") or (ld.get("priceRange") if isinstance(ld.get("priceRange"), str) else None)
    tel = ld.get("telephone")
    tel = tel.strip() if isinstance(tel, str) and tel.strip() else None

    categories = list(parsed.get("categories") or [])
    cuisine = categories[0] if categories else None
    area_name = parsed.get("area") or address_obj.get("addressLocality")
    area_genre = (
        f"{area_name} / {cuisine}"
        if area_name and cuisine
        else (cuisine or area_name)
    )
    row: dict[str, Any] = {
        "provider": "chope",
        "provider_id": f"chope:{slug or rid}" if (slug or rid) else None,
        "id": slug or rid,
        "slug": slug,
        "rid": rid,
        "booking_url": client.booking_url(rid) if rid else None,
        "name": (ld.get("name") or parsed.get("name") or "").strip() or None,
        "url": client.restaurant_url(slug, city=city, locale=locale) if slug else None,
        "rating": rating,
        "reviews": reviews_count,
        "price_range": price_range,
        "categories": categories,
        "cuisine": cuisine,
        "area_genre": area_genre,
        "address": address,
        "telephone": tel,
        "geo": geo,
        "hours": parsed.get("hours"),
        "photo_url": cover,
        "hero_photo_urls": photos[:5],
        "reviews_recent": [r for r in recent_reviews if r.get("excerpt")],
    }
    if include_photos:
        row["photos"] = photos
    if include_menu:
        row.update(_extract_menu(parsed))
    return row


def _extract_menu(parsed: dict[str, Any]) -> dict[str, Any]:
    dishes = list(parsed.get("menu_highlights") or [])
    pdfs = list(parsed.get("menu_pdfs") or [])
    food_photos = [d["photo_url"] for d in dishes if d.get("photo_url")]
    status = "partial" if (dishes or pdfs) else "unavailable"
    out: dict[str, Any] = {
        "dishes": dishes,
        "menu": dishes,
        "menu_photos": [],
        "food_photo_urls": food_photos,
        "menu_status": status,
        "menu_scope": "menu_highlights" if dishes else "menu_link" if pdfs else "unavailable",
    }
    if pdfs:
        out["menu_links"] = pdfs
        out["menu_files"] = [pdf["url"] for pdf in pdfs if pdf.get("url")]
        out["menu_url"] = pdfs[0]["url"]
    return out


def _sort_rows(rows: list[dict[str, Any]], query: SearchQuery) -> list[dict[str, Any]]:
    mode = order(query)
    if mode in _PRICE_DESC:
        return sorted(rows, reverse=True, key=lambda r: len(r.get("price_range") or ""))
    if mode in _PRICE_ASC:
        return sorted(rows, key=lambda r: (not r.get("price_range"), len(r.get("price_range") or "")))
    return ranked(rows, query)


class ChopeCatalog(ReviewList):
    """Read-only ``VenueCatalog`` implementation for Chope (SG, TH, ID, CN)."""

    def __init__(self, *, opener=None):
        self._opener = opener

    @staticmethod
    def directory_url_matches(url, market, area):
        city, _ = client.parse_url(url)
        return client.market_of_city(city) == market and city == client.resolve_city(market, area)

    detail_has_photos = True

    def restaurant_id(self, url: str) -> str | None:
        return restaurant_id(url)

    def booking_link(self, url: str, locale: str = "en") -> str | None:
        return booking_link(url, locale)

    @staticmethod
    def supports_area(market: str | None, area: str | None) -> bool:
        return (market or "").upper() in client.SUPPORTED_MARKETS and bool(client.resolve_city(market, area))

    def listing(self, query: SearchQuery):
        city = client.resolve_city(query.market, query.area)
        if not city:
            raise ValueError(f"Unsupported Chope area: {query.area or query.market}")
        rows = self.search(replace(query, pages=1, sort=None))
        return self.candidates(rows, query, {"chope.co", "www.chope.co"})

    def search(self, query: SearchQuery) -> list[dict[str, Any]]:
        city = client.resolve_city(query.market, query.area)
        if not city:
            return []

        raw_words = (query.keyword or " ".join(query.dish) or "").strip()
        genre_word = (query.genre or "").strip()
        cuid = client.cuisine_id(city, genre_word) if genre_word else None
        if not cuid and raw_words:
            cuid = client.cuisine_id(city, raw_words)
            if cuid and raw_words.casefold() == client.cuisine_query(raw_words).casefold():
                raw_words = ""

        district = client.district_query(query.market, query.area)
        loid = client.location_id(city, district or query.area)
        if raw_words:
            base_queries = client.search_queries(raw_words) or [raw_words]
        elif genre_word and not cuid:
            base_queries = client.search_queries(genre_word) or [genre_word]
        else:
            base_queries = [None]

        # When we have an exact Chope `loids` id, pass it as a server filter instead
        # of stuffing the district name into `restaurant_keyword`.
        if district and not loid:
            queries = [
                f"{district} {q}".strip() if q and district.casefold() not in q.casefold() else (q or district)
                for q in base_queries
            ]
        else:
            queries = base_queries

        pages = max(1, int(query.pages or 1))
        if query.min_rating is not None or order(query) in BY_RATING | _PRICE_ASC | _PRICE_DESC:
            pages = max(pages, 2)

        def fetch(text: str | None, page: int) -> list[dict[str, Any]]:
            return client.search_restaurants(
                city,
                keyword=text,
                cuids=cuid,
                loids=loid,
                # A local currency ceiling cannot safely select ordinal dollar tags.
                ops=None,
                sort=query.sort or ("rating" if order(query) in BY_RATING else None),
                page=max(0, page - 1),
                date=query.vacancy_date,
                time=query.vacancy_time,
                adults=query.people,
                locale=query.locale,
                opener=self._opener,
            ).get("items") or []

        rows = collect(
            query,
            queries,
            fetch,
            lambda item: _normalize_card(item, query.area, query.locale),
            page_size=_PAGE_SIZE,
            pages=pages,
        )
        quarter = client.bali_district(city, query.area)
        if quarter:
            rows = [row for row in rows if quarter.casefold() in (row.get("address") or "").casefold()]
        selected = _sort_rows(rows, query)[:limit(query)]
        return [{**row, **genre_mark(query)} for row in selected]

    def detail(
        self,
        url: str,
        locale: str = "en",
        *,
        include_menu: bool = True,
        include_photos: bool = False,
        review_size: int = 10,
    ) -> dict[str, Any]:
        city, slug = _resolve_city_and_slug(url)
        parsed = client.restaurant_detail(slug, city=city, locale=locale, opener=self._opener)
        return _normalize_detail(parsed, locale=locale, include_menu=include_menu, include_photos=include_photos)

    def menus(self, venue: dict[str, Any], locale: str = "en", info: dict | None = None) -> dict[str, Any]:
        if (known := known_menu(info, "menu_links", "menu_files", "food_photo_urls")) is not None:
            return dict(known, menu_url=info.get("menu_url"),
                        **{k: info[k] for k in ("menu_scope", "menu_source") if k in info})
        target = target_of(venue, "url", "slug", "id")
        city, slug = _resolve_city_and_slug(str(target))
        parsed = client.restaurant_detail(slug, city=city, locale=locale, opener=self._opener)
        return _extract_menu(parsed)

    def enrich(
        self,
        venue: dict[str, Any],
        locale: str = "en",
        *,
        include_gallery: bool = True,
        meal: str | None = None,
        menu_mode: str = "always",
    ) -> dict[str, Any]:
        target = target_of(venue, "url", "slug", "id")
        return self.detail(
            str(target),
            locale,
            include_menu=menu_mode != "never",
            include_photos=include_gallery,
        )

    def gallery(self, venue: dict[str, Any], locale: str = "en", *, categories=(1, 3, 4)) -> dict[str, Any]:
        target = target_of(venue, "url", "slug", "id")
        city, slug = _resolve_city_and_slug(str(target))
        parsed = client.restaurant_detail(slug, city=city, locale=locale, opener=self._opener)
        photos = parsed.get("photos") or []
        return {
            "provider": "chope",
            "id": slug,
            "url": client.restaurant_url(slug, city=city, locale=locale),
            "photos": photos,
            "count": len(photos),
        }

    def availability_slots(
        self,
        venue: dict[str, Any],
        date: str,
        people: int = 2,
        locale: str = "en",
    ) -> list[str]:
        """Return sorted available ``HH:MM`` times for ``date`` and ``people``."""
        target = target_of(venue, "url", "slug", "id")
        city, slug = _resolve_city_and_slug(str(target))
        rid = venue.get("rid")
        if not rid:
            detail = client.restaurant_detail(slug, city=city, opener=self._opener)
            rid = detail.get("rid")
        if not rid:
            return []
        return [slot["time"] for slot in client.get_times(str(rid), date, city=city, adults=people or 2, opener=self._opener)]

    def availability_sections(
        self,
        venue: dict[str, Any],
        date: str,
        time: str,
        people: int = 2,
        locale: str = "en",
    ) -> list[dict[str, Any]]:
        """Return available seating sections for ``date``, ``time``, and ``people``."""
        target = target_of(venue, "url", "slug", "id")
        city, slug = _resolve_city_and_slug(str(target))
        rid = venue.get("rid")
        if not rid:
            detail = client.restaurant_detail(slug, city=city, opener=self._opener)
            rid = detail.get("rid")
        if not rid:
            return []
        return client.get_availability_sections(
            str(rid), date, time, city=city, adults=people or 2, opener=self._opener,
        )


def booking_check(args, *, catalog: ChopeCatalog | None = None) -> dict[str, Any]:
    """Pre-check Chope live timeslots, seating sections, and reservation charges (never submits)."""
    from tabetai.domain.values import large_party_feedback

    cat = catalog or ChopeCatalog()
    url = getattr(args, "url", None)
    raw_id = getattr(args, "id", None) or url
    if not raw_id:
        raise ValueError("booking-check needs --url or --id for Chope")
    people = getattr(args, "people", 2) or 2
    raw_wanted = getattr(args, "time", None)
    wanted = client.parse_time_label(raw_wanted) or raw_wanted
    date = args.date

    # Allow passing a direct book.chope.co/booking?rid=... URL without slug lookup
    rid_from_url = client.booking_rid_from_url(str(raw_id))
    if rid_from_url:
        city = client.clock_city(rid_from_url) or client.resolve_city(None, getattr(args, "area", None)) or "singapore"
        slug = rid_from_url
        rid = rid_from_url
        page_url = client.booking_url(rid_from_url)
    else:
        city, slug = _resolve_city_and_slug(str(raw_id))
        detail = client.restaurant_detail(slug, city=city, opener=cat._opener)
        rid = detail.get("rid")
        page_url = client.restaurant_url(slug, city=city)
    direct_book_url = client.booking_url(rid) or page_url

    if not rid:
        return {
            "provider": "chope",
            "id": slug,
            "date": date,
            "time": wanted,
            "people": people,
            "slots": [],
            "slot_available": None,
            "times_status": "times_not_shown",
            "availability_status": "unknown",
            "form_url": page_url,
            "form": {"plans": [], "requires_card": False, "login_required": False},
        }

    failed: list[str] = []
    raw_slots, ok = optional(
        lambda: client.get_times(
            str(rid),
            date,
            city=city,
            adults=people,
            selected_time=wanted or "",
            opener=cat._opener,
        ),
        failed,
    )
    slots_raw = raw_slots if ok and isinstance(raw_slots, list) else []
    slots = [{**s, "form_url": direct_book_url} for s in slots_raw]
    matched = next((s for s in slots if s.get("time") == wanted), None) if wanted else None

    # Its answer is the same for a full day, a day off, a day that is not open yet and a party that it does not take.
    why = day_times.other_party(people, lambda two: client.get_times(str(rid), date, city=city, adults=two, opener=cat._opener)) \
        if ok and not slots else None

    sections: list[dict[str, Any]] = []
    # Only query seating sections for a confirmed available slot (or the first
    # available slot when no specific time was requested).
    query_label = (matched or {}).get("label") or (slots[0]["label"] if (not wanted and slots) else None)
    if query_label:
        loaded_sections, sec_ok = optional(
            lambda: client.get_availability_sections(
                str(rid),
                date,
                query_label,
                city=city,
                adults=people,
                opener=cat._opener,
            ),
            failed,
        )
        if sec_ok and isinstance(loaded_sections, list):
            sections = loaded_sections

    requires_charge = any(
        str(s.get("reservation_charge") or "0") not in ("", "0", "0.0", "0.00")
        for s in ([matched] if matched else slots)
    )
    feedback = large_party_feedback(people, slots)

    result: dict[str, Any] = {
        "provider": "chope",
        "id": slug,
        "rid": rid,
        "date": date,
        "time": wanted,
        "people": people,
        "slots": slots,
        "sections": sections,
        **day_times.listed([slot["time"] for slot in slots], wanted, why),
        "times_source": "chope_get_times" if slots else None,
        "form_url": direct_book_url,
        "guest_booking": True,
        "account_required": False,
        "form": {
            "sections": sections,
            "requires_card": requires_charge,
            "login_required": False,
            "guest_booking_supported": True,
            "note": "Chope bookings open book.chope.co directly; reservation_charge indicates if a fee/deposit applies.",
        },
    }
    if feedback:
        result["large_party"] = feedback
    if failed:
        result["read_failed"] = failed
    return result


def create_catalog() -> ChopeCatalog:
    """Factory called by ``providers.registry``."""
    return ChopeCatalog()

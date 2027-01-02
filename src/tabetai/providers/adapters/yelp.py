"""Read-only Yelp adapter backed by pure-HTTP GraphQL persisted queries.

This adapter exposes Yelp through Tabetai's ``VenueCatalog`` interface so
``--provider yelp`` and ``https://www.yelp.com/biz/...`` URLs resolve cleanly
through ``providers.registry``. It never submits, edits, or cancels bookings.

Keyword and name search use ``genericBusinessSearch``. ``GetSuggestions``
stays as the fallback when that listing is empty. The public ``/menu/{alias}``
page supplies the full menu when Yelp publishes one. Operations beyond those
queries require Yelp's 22-character ``encBizId``.
``providers.yelp.resolve_enc_biz_id`` turns an alias or URL into that id over
the same GraphQL endpoint, and ``EncBizIdPool`` caches the mapping locally.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import re
from typing import Any
from urllib.parse import quote, urlencode

from tabetai.domain.context_evidence import native_locality
from tabetai.domain.review_integrity import audit as audit_reviews
from tabetai.domain.market_directory import MARKET_DIRECTORY
from tabetai.domain.market_food import search_word
from tabetai.domain.values import restaurant_photos
from tabetai.domain.venue import near_the_rest, same_listing, same_place
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters.list_workflow import (
    BY_RATING, BY_REVIEWS, genre_mark, limit, order, ranked, target_of, with_gallery,
)
from tabetai.providers.adapters import day_times
from tabetai.providers.clients import google_places, google_reserve, yelp as client
from tabetai.providers.clients.listing import passes_rating
from tabetai.providers.transport.cooldown import optional

WEB_BASE = "https://www.yelp.com"


def restaurant_id(value: str | None) -> str | None:
    """Return a Yelp ``encBizId`` or normalized alias extracted from ``value``."""
    if client.is_enc_biz_id(value):
        return value
    return client.normalize_alias(value)


def booking_link(value: str | None, locale: str = "tw") -> str | None:
    """Return the canonical HTTPS Yelp business URL for an alias or URL."""
    alias = client.normalize_alias(value)
    # An alias can have 22 characters too (taste-of-japan-chicago). An id has capitals.
    if not alias or client.is_enc_biz_id(value) and value != value.lower():
        return None
    return f"{WEB_BASE}/biz/{quote(alias, safe='-_.~')}"


def reservation_url(
    value: str | None,
    *,
    date: str | None = None,
    time: str | None = None,
    people: int | None = None,
) -> str | None:
    """Return a prefilled HTTPS Yelp guest-reservation URL for an alias or URL."""
    alias = client.normalize_alias(value)
    if not alias or (client.is_enc_biz_id(value) and value != value.lower()):
        return None
    params: dict[str, Any] = {"source": "yelp_biz"}
    if date:
        params["date"] = dt.date.fromisoformat(date.strip()).isoformat()
    if time:
        parts = time.strip().split(":")
        if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
            hour, minute = int(parts[0]), int(parts[1])
            if 0 <= hour <= 23 and 0 <= minute <= 59:
                params["time"] = f"{hour:02d}{minute:02d}"
        else:
            digits = time.strip().replace(":", "")[:4]
            if len(digits) == 4 and digits.isdigit():
                params["time"] = digits
    if people is not None:
        params["covers"] = max(1, int(people))
    return f"{WEB_BASE}/reservations/{quote(alias, safe='-_.~')}?{urlencode(params)}"


def _in_europe(geo: dict[str, Any] | None) -> bool:
    lat, lng = (geo or {}).get("latitude"), (geo or {}).get("longitude")
    return isinstance(lat, (int, float)) and isinstance(lng, (int, float)) and lat > 35 and -25 < lng < 30


def _format_address(location: dict[str, Any] | None, geo: dict[str, Any] | None = None) -> str | None:
    """The address in one line. In Europe the code belongs beside the city and nobody writes Yelp's region code."""
    if not isinstance(location, dict):
        return None
    addr = location.get("address")
    if not isinstance(addr, dict):
        return None
    parts = [
        addr.get("addressLine1"),
        addr.get("addressLine2"),
        addr.get("addressLine3"),
    ]
    city, region, code = (str(addr.get(key) or "").strip() for key in ("city", "regionCode", "postalCode"))
    if code and city and _in_europe(geo):
        parts.append(f"{code} {city}" if code[0].isdecimal() else f"{city} {code}")  # 75001 Paris, London WC2H 7BN
    else:
        parts += [city, region, code]
    text = ", ".join(p.strip() for p in parts if isinstance(p, str) and p.strip())
    return text or None


def _categories(biz: dict[str, Any]) -> list[str]:
    rows = biz.get("categories") or []
    return [r["title"] for r in rows if isinstance(r, dict) and isinstance(r.get("title"), str) and r["title"]]


def _photo_url(biz: dict[str, Any]) -> str | None:
    primary = biz.get("primaryPhoto") or {}
    photo_url = primary.get("photoUrl") or {}
    return _large(photo_url.get("url"))


def _page_photos(biz: dict[str, Any]) -> list[str]:
    """The first photos on the page, which names them by id. Yelp does not say who took them."""
    items = ((biz.get("media") or {}).get("orderedMediaItems") or {}).get("edges") or []
    nodes = [item.get("node") or {} for item in items if isinstance(item, dict)]
    return [f"https://s3-media0.fl.yelpcdn.com/bphoto/{node['encid']}/l.jpg" for node in nodes
            if node.get("__typename") == "BusinessPhoto" and client.is_enc_biz_id(node.get("encid"))][:5]


def _large(url: Any) -> str | None:
    """The 600 px file of a photo. Search answers name thumbnails such as 90s.jpg, which blur on a card."""
    if not isinstance(url, str) or not url:
        return None
    return re.sub(r"(/bphoto/[^/]+/)(?:\d+s|ss|ms|s|m)\.jpg$", r"\1l.jpg", url)


_DAY_LABELS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _normalize_hours(hours_biz: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(hours_biz, dict):
        return []
    op_hours = hours_biz.get("operationHours") or {}
    week = op_hours.get("regularHoursMergedWithSpecialHoursForCurrentWeek") or []
    result: list[dict[str, Any]] = []
    for day in week:
        if not isinstance(day, dict):
            continue
        # The week names its days ("Mon") where the current day numbers them.
        index = day.get("dayIndex")
        if not isinstance(index, int) and day.get("dayOfWeekShort") in _DAY_LABELS:
            index = _DAY_LABELS.index(day["dayOfWeekShort"])
        slots = ["00:00 - 24:00" if slot.strip().lower() == "open 24 hours" else slot
                 for slot in day.get("hours") or [] if isinstance(slot, str)]
        result.append(
            {
                "dayIndex": index,
                "hours": slots,
                "isClosed": bool(day.get("isClosed")) or slots == ["Closed"],
            }
        )
    return result


def _hours_text(week: list[dict[str, Any]]) -> str | None:
    """Turn Yelp's weekly hours into one line the ranking and cards can read."""
    parts = []
    for day in week:
        index = day.get("dayIndex")
        label = _DAY_LABELS[index] if isinstance(index, int) and 0 <= index < 7 else str(index)
        slots = [slot for slot in day.get("hours") or [] if isinstance(slot, str) and slot]
        if day.get("isClosed") or not slots:
            parts.append(f"{label} closed")
        else:
            parts.append(f"{label} {', '.join(slots)}")
    return "; ".join(parts) or None


def _normalize_review(node: dict[str, Any]) -> dict[str, Any]:
    author = node.get("author") or {}
    created = node.get("createdAt") or {}
    text_obj = node.get("text") or {}
    return {
        "id": node.get("encid"),
        "rating": node.get("rating"),
        "author": author.get("displayName"),
        "author_location": author.get("displayLocation"),
        "created_at": created.get("localDateTimeForBusiness"),
        "excerpt": text_obj.get("full") if isinstance(text_obj, dict) else None,
        "language": text_obj.get("language") if isinstance(text_obj, dict) else None,
    }


def _normalize_business(
    biz: dict[str, Any],
    *,
    hours_biz: dict[str, Any] | None = None,
    map_biz: dict[str, Any] | None = None,
    review_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    enc_id = biz.get("encid")
    alias = biz.get("alias")
    url = booking_link(alias) if alias else None
    price_range = biz.get("priceRange") or {}
    phone = (biz.get("phoneNumber") or {}).get("formatted")
    geo = ((map_biz or biz).get("location") or {}).get("geoCoordinate") or {}
    location = biz.get("location") if isinstance(biz.get("location"), dict) else {}
    addr = location.get("address") if isinstance(location.get("address"), dict) else {}
    locality = (native_locality("yelp", enc_id, "business.location.address", city=addr.get("city"),
                                region=addr.get("regionCode"), country=addr.get("countryCode") or addr.get("country"))
                if client.is_enc_biz_id(enc_id) else {})
    venue: dict[str, Any] = {
        "provider": "yelp",
        "provider_id": f"yelp:{enc_id}" if enc_id else None,
        "encBizId": enc_id,
        "alias": alias,
        "name": biz.get("name"),
        "url": url,
        "rating": biz.get("rating"),
        "reviews": biz.get("reviewCount"),
        "price_range": price_range.get("display") if isinstance(price_range, dict) else None,
        "categories": _categories(biz),
        "address": _format_address(biz.get("location"), geo),
        **locality,
        "telephone": phone if isinstance(phone, str) and phone else None,
        "geo": {"lat": geo["latitude"], "lng": geo["longitude"]} if geo.get("latitude") and geo.get("longitude") else None,
        "photo_url": _photo_url(biz),
    }
    if hours_biz is not None:
        venue["is_closed"] = bool(hours_biz.get("isClosed"))
        venue["hours"] = _hours_text(_normalize_hours(hours_biz))
    if review_data is not None:
        records = []
        for node in review_data.get("reviews") or []:
            author = node.get("author") or {}
            text = node.get("text") or {}
            records.append(dict(id=node.get("encid"), author_id=author.get("encid"),
                                author_reviews=author.get("reviewCount"),
                                text=text.get("full") if isinstance(text, dict) else None))
        if audit := audit_reviews(records):
            venue["review_integrity"] = {"yelp": audit}
        venue["review_counts_by_rating"] = review_data.get("reviewCountsByRating")
        venue["review_counts_by_language"] = review_data.get("reviewCountsByLanguage")
        venue["reviews_recent"] = [_normalize_review(r) for r in review_data.get("reviews") or []]
    return venue


def _late(clock: str | None) -> bool:
    if not clock:
        return False
    minute = int(clock[:2]) * 60 + int(clock[3:5])
    return minute >= 22 * 60 or minute < 4 * 60


class YelpCatalog:
    """Read-only ``VenueCatalog`` implementation for Yelp."""

    def __init__(self, *, pool: client.EncBizIdPool | None = None, opener=None):
        self._pool = pool
        self._opener = opener

    def restaurant_id(self, url: str) -> str | None:
        return restaurant_id(url)

    def booking_link(self, url: str, locale: str = "tw") -> str | None:
        return booking_link(url, locale)

    def search(self, query: SearchQuery) -> list[dict[str, Any]]:
        location = (query.area or "").strip()
        if not location:
            return []
        country = MARKET_DIRECTORY.get(query.market, ("",))[0]
        if query.market not in ("US", "JP") and country and country.casefold() not in location.casefold():
            location = f"{location}, {country}"  # Valencia alone is a city in California
        words = (query.keyword or " ".join(query.dish) or search_word(query.genre, "US") or "").strip()
        if not words and query.going_now and _late(query.vacancy_time):
            # At 01:00 a plain restaurant list is mostly closed doors; Yelp's
            # own late-night list is nearly all places still open.
            words = "late night"
        words = words or "restaurants"
        most = limit(query)
        pages = max(1, int(query.pages or 1))
        start_page = max(1, int(query.start_page or 1))
        want = min(client._SEARCH_MAX, max(most * pages, most * start_page))
        if query.min_rating is not None or order(query) in BY_RATING | BY_REVIEWS:
            want = client._SEARCH_MAX
        hits: list[dict[str, Any]] = []
        try:
            hits = client.search_businesses(
                words, location, first=want, locale=query.locale, opener=self._opener, pool=self._pool
            )
        except (client.YelpQueryError, ValueError, OSError):
            hits = []
        if hits:
            rows = self._hydrate_search(hits, query.locale, hours=query.going_now)
        else:
            rows = self._suggest_search(words, location, query.locale, most)
        rows = ranked([row for row in near_the_rest(rows) if passes_rating(row, query.min_rating)], query)
        start = (start_page - 1) * most
        labeled = []
        for row in rows[start:start + most]:
            kinds = ", ".join(row.get("categories") or [])
            labeled.append({
                **row,
                "cuisine": kinds or None,
                "area_genre": " / ".join(part for part in (query.area.strip(), kinds) if part),
                **genre_mark(query),
            })
        return labeled

    def listing(self, query: SearchQuery) -> list[dict[str, Any]]:
        """Restaurants for the asked food as a second list, wide enough to compare ratings in."""
        return self.search(SearchQuery(
            area=query.area, genre=query.genre, dish=query.dish, keyword=query.keyword,
            people=query.people, locale=query.locale, market=query.market, limit=client._SEARCH_MAX,
            going_now=query.going_now, vacancy_time=query.vacancy_time,
        ))

    def _hydrate_search(self, hits: list[dict[str, Any]], locale: str, *, hours: bool = False) -> list[dict[str, Any]]:
        ids = [hit["encid"] for hit in hits if client.is_enc_biz_id(hit.get("encid"))]
        listed = {"businesses": [], "map": []}
        # Going now, the list itself must say who is open: a detail page per
        # place is too slow to screen the pool, and hours batch ten at a time.
        # They load beside the list, not after it.
        with ThreadPoolExecutor(max_workers=1) as executor:
            asking = (executor.submit(client.business_hours, ids, opener=self._opener, pool=self._pool)
                      if hours and ids else None)
            if ids:
                try:
                    listed = client.business_list(
                        ids, include_map=True, locale=locale, opener=self._opener, pool=self._pool
                    )
                except (KeyError, client.YelpQueryError, ValueError, OSError):
                    listed = {"businesses": [], "map": []}
            try:
                hours_by_id = asking.result() if asking else {}
            except (KeyError, client.YelpQueryError, ValueError, OSError):
                hours_by_id = {}
        by_id = {biz.get("encid"): biz for biz in listed.get("businesses") or [] if isinstance(biz, dict)}
        map_by_id = {biz.get("encid"): biz for biz in listed.get("map") or [] if isinstance(biz, dict)}
        rows: list[dict[str, Any]] = []
        for hit in hits:
            enc_id = hit.get("encid")
            facts = by_id.get(enc_id) or hit
            row = _normalize_business(facts, map_biz=map_by_id.get(enc_id), hours_biz=hours_by_id.get(enc_id))
            if not row.get("address"):
                row["address"] = _format_address(hit.get("location"))
            if not row.get("photo_url"):
                row["photo_url"] = _photo_url(hit)
            if not row.get("name"):
                row["name"] = hit.get("name")
            if row.get("name") and (row.get("url") or row.get("encBizId")):
                rows.append(row)
        return rows

    def _suggest_search(self, prefix: str, location: str, locale: str, limit: int) -> list[dict[str, Any]]:
        suggestions = client.suggest(prefix, location, opener=self._opener, pool=self._pool)
        biz_hits = [row for row in suggestions if row.get("type") == "business" and row.get("alias")][:limit]
        resolved_ids: list[str] = []
        for hit in biz_hits:
            try:
                enc_id = client.resolve_enc_biz_id(hit["alias"], opener=self._opener, pool=self._pool)
            except (KeyError, client.YelpQueryError, ValueError, OSError):
                continue
            if enc_id not in resolved_ids:
                resolved_ids.append(enc_id)

        hydrated_by_alias: dict[str, dict[str, Any]] = {}
        if resolved_ids:
            try:
                listed = client.business_list(
                    resolved_ids, include_map=True, locale=locale, opener=self._opener, pool=self._pool
                )
            except (KeyError, client.YelpQueryError, ValueError, OSError):
                listed = {"businesses": [], "map": []}
            map_by_id = {b.get("encid"): b for b in listed.get("map") or [] if isinstance(b, dict)}
            for biz in listed.get("businesses") or []:
                if not isinstance(biz, dict):
                    continue
                norm = _normalize_business(biz, map_biz=map_by_id.get(biz.get("encid")))
                if norm.get("alias"):
                    hydrated_by_alias[client.normalize_alias(norm["alias"]) or norm["alias"]] = norm

        results: list[dict[str, Any]] = []
        for hit in biz_hits:
            alias_norm = client.normalize_alias(hit["alias"]) or hit["alias"]
            if alias_norm in hydrated_by_alias:
                facts = hydrated_by_alias[alias_norm]
                # The facts often lack an address. The suggestion's street still proves which shop it is.
                results.append({**facts, "address": facts.get("address") or hit.get("subtitle")})
            else:
                results.append(
                    {
                        "provider": "yelp",
                        "provider_id": None,
                        "encBizId": None,
                        "alias": hit["alias"],
                        "name": hit.get("title"),
                        "area": hit.get("subtitle"),
                        "url": booking_link(hit["alias"]),
                        "identity_status": "needs_enc_biz_id",
                    }
                )
        return results

    def counterpart(self, place: dict[str, Any], market: str, locale: str = "tw") -> dict[str, Any] | None:
        """Yelp's page of a known restaurant, with its rating and opening hours."""
        city = ", ".join(part.strip() for part in (place.get("address") or "").split(",")[-2:])
        # Google adds the city to some names: "Sushi Nova - Chicago".
        names = dict.fromkeys((place["name"], place["name"].split(" - ")[0].strip()))
        rows = next((found for name in names if (found := self.search(SearchQuery(area=city, keyword=name, limit=5, going_now=True)))), [])
        for row in rows:
            if row.get("url") and same_listing(place, {**row, "address": row.get("address") or row.get("area")}):
                return {**row, "cover_urls": self._few_photos(row)}
        return None

    def _few_photos(self, row: dict[str, Any]) -> list[str]:
        """The first photos on the page. A card gets by without them."""
        ident = row.get("encBizId")
        if not ident:
            return []
        found, _ = optional(lambda: client.scrollable_photos([ident], opener=self._opener, pool=self._pool), {})
        return [url for item in found.get(ident, [])[:5] if (url := _large((item.get("photoUrl") or {}).get("url")))]

    def detail(self, url: str, locale: str = "tw", *, max_review_pages: int = 1, per_page: int = 10,
               include_reviews: bool = True) -> dict[str, Any]:
        def reviews(ident):
            return client.all_reviews(ident, per_page=per_page, max_pages=max_review_pages,
                                      opener=self._opener, pool=self._pool)

        # A search already resolved the business. Only that stable identity
        # permits independent reads. Aliases still need the authoritative ID.
        if client.is_enc_biz_id(url) and include_reviews:
            with ThreadPoolExecutor(max_workers=1) as executor:
                pending = executor.submit(reviews, url)
                details = client.business_details(url, opener=self._opener, pool=self._pool)
                if details["encBizId"] != url:
                    raise ValueError("Unexpected Yelp business identity")
                review_data = pending.result()
        else:
            details = client.business_details(url, opener=self._opener, pool=self._pool,
                                              **({"include_not_recommended": False} if not include_reviews else {}))
            if client.is_enc_biz_id(url) and details["encBizId"] != url:
                raise ValueError("Unexpected Yelp business identity")
            review_data = reviews(details["encBizId"]) if include_reviews else None
        biz = details.get("jsonld") or {}
        if not biz:
            # Some pages expose the alias and name only in the reviews result.
            if review_data is None:
                review_data = reviews(details["encBizId"])
            biz = {"encid": details["encBizId"], "alias": review_data.get("alias"), "name": review_data.get("name")}
        venue = _normalize_business(biz, hours_biz=details.get("hours"), review_data=review_data)
        venue["not_recommended"] = details.get("not_recommended")
        venue["services"] = details.get("services")
        venue["cover_urls"] = _page_photos(biz)
        venue.update(self.menus(venue, locale))
        return venue

    def menu_detail(self, url: str, locale: str = "tw") -> dict:
        return self.detail(url, locale, include_reviews=False)

    def enrich(
        self,
        venue: dict[str, Any],
        locale: str = "tw",
        *,
        include_gallery: bool = True,
        meal: str | None = None,
        menu_mode: str = "always",
    ) -> dict[str, Any]:
        target = target_of(venue, "encBizId", "url", "alias")
        return with_gallery(self, self.detail(target, locale), locale, include_gallery)

    def enrich_for_ranking(self, venue: dict[str, Any], locale: str = "tw") -> dict[str, Any]:
        """The restaurant page, its rating here, a photo and what its guests wrote."""
        target = target_of(venue, "encBizId", "url", "alias")
        info = self.detail(target, locale)
        # Yelp does not say who took its photos, so they follow those of the restaurant itself.
        return {**venue, **info, "photo_url": _large(info.get("photo_url")) or _large(venue.get("photo_url"))}

    def enrich_shortlist(self, venue: dict[str, Any], locale: str = "tw", *, on_photos=None, **_) -> dict[str, Any]:
        info = self.enrich_for_ranking(venue, locale)
        if on_photos:
            on_photos(restaurant_photos(info)[:5])
        return info

    def menus(self, venue: dict[str, Any], locale: str = "tw", info: dict | None = None) -> dict[str, Any]:
        target = (
            venue.get("encBizId")
            or venue.get("alias")
            or venue.get("url")
            or (info or {}).get("encBizId")
            or (info or {}).get("alias")
            or (info or {}).get("url")
        )
        if not target:
            return {"menu": [], "dishes": [], "menu_status": "unavailable", "_menu_failed": True}
        try:
            found = client.restaurant_menu(str(target), locale=locale, opener=self._opener, pool=self._pool)
        except (KeyError, client.YelpQueryError, ValueError, OSError):
            return {"menu": [], "dishes": [], "menu_status": "unavailable", "_menu_failed": True}
        return {
            "menu": found.get("menu") or [],
            "dishes": found.get("dishes") or found.get("menu") or [],
            "menu_url": found.get("menu_url"),
            "official_menu_url": found.get("official_menu_url"),
            "menu_status": found.get("menu_status") or "unavailable",
            "menu_scope": found.get("menu_scope"),
            "menu_hints_only": bool(found.get("menu_hints_only")),
            "menu_source": found.get("menu_source"),
            "_menus_deferred": False,
        }

    def gallery(self, venue: dict[str, Any], locale: str = "tw", *, categories=(1, 3, 4)) -> dict[str, Any]:
        target = target_of(venue, "encBizId", "url", "alias")
        enc_id = client._require_enc_biz_id(target, pool=self._pool, opener=self._opener)
        photo_map = client.scrollable_photos([enc_id], opener=self._opener, pool=self._pool)
        photos: list[str] = []
        for item in photo_map.get(enc_id, []):
            url = _large((item.get("photoUrl") or {}).get("url"))
            if url and url not in photos:
                photos.append(url)
        alias = venue.get("alias")
        return {
            "provider": "yelp",
            "encBizId": enc_id,
            "url": booking_link(alias) if alias else venue.get("url"),
            "photos": photos,
            "count": len(photos),
        }

    def check_availability(
        self,
        venue: dict[str, Any],
        date: str,
        *,
        time: str = "19:00",
        people: int = 2,
        lang: str = "en",
        country: str | None = None,
        find=None,
        reserve=None,
    ) -> dict[str, Any]:
        """Read Yelp-synced availability via Reserve with Google and attach guest booking links.

        Reuses ``venue["google_reserve_url"]`` when present; otherwise verifies a
        Google Maps match via ``same_place``. Never mislabels non-Yelp partner
        inventory as Yelp availability. Returns ``availability_status: "unknown"``
        when the venue cannot be matched, has no Reserve with Google link, is not
        backed by Yelp, or the remote read fails.
        """
        alias = client.normalize_alias(venue.get("alias") or venue.get("url"))
        yelp_url = reservation_url(alias, date=date, time=time, people=people) if alias else None
        market_country = (country or venue.get("country") or "us").strip().lower()
        base: dict[str, Any] = {
            "provider": "yelp",
            "alias": alias,
            "date": date,
            "time": time,
            "people": max(1, int(people)),
            "slots": [],
            "yelp_reservation_url": yelp_url,
            "google_reserve_url": None,
            "slot_available": None,
        }
        reserve_link = google_reserve.booking_link(venue.get("google_reserve_url"))
        tz_name = venue.get("time_zone")
        if not reserve_link:
            name = (venue.get("name") or "").strip()
            if not name:
                return {**base, "availability_status": "unknown", "availability_reason": "missing_name"}
            geo = venue.get("geo") if isinstance(venue.get("geo"), dict) else None
            near = (
                {"lat": geo["lat"], "lng": geo["lng"]}
                if geo and geo.get("lat") is not None and geo.get("lng") is not None
                else None
            )
            query = " ".join(part for part in (name, (venue.get("address") or "").strip()) if part)
            search_fn = find or google_places.search
            try:
                hits = search_fn(query, near=near, lang=lang, country=market_country)
            except OSError:
                return {**base, "availability_status": "unknown", "availability_reason": "lookup_failed"}
            matched = next((hit for hit in hits or () if same_place(venue, hit) is True), None)
            if not matched:
                return {**base, "availability_status": "unknown", "availability_reason": "place_unverified"}
            reserve_link = next(
                filter(None, (google_reserve.booking_link(link) for link in matched.get("booking") or ())),
                None,
            )
            tz_name = matched.get("time_zone") or tz_name
            if not reserve_link:
                return {**base, "availability_status": "unknown", "availability_reason": "no_google_reserve_link"}
        reserve_fn = reserve or google_reserve.availability
        try:
            found = reserve_fn(
                reserve_link,
                date=date,
                time=time,
                party_size=people,
                timezone=tz_name,
                lang=lang,
                country=market_country,
            )
        except OSError:
            return {
                **base,
                "google_reserve_url": reserve_link,
                "availability_status": "unknown",
                "availability_reason": "lookup_failed",
            }
        partner = found.get("partner")
        if (partner or "").casefold() != "yelp":
            return {
                **base,
                "google_reserve_url": found.get("url") or reserve_link,
                "partner": partner,
                "availability_status": "unknown",
                "availability_reason": "non_yelp_partner",
            }
        slots = [
            {
                **slot,
                "google_reserve_url": slot.get("form_url"),
                "yelp_reservation_url": reservation_url(
                    alias, date=slot.get("date"), time=slot.get("time"), people=people
                )
                if alias
                else None,
            }
            for slot in found.get("slots") or ()
        ]
        result: dict[str, Any] = {
            **base,
            "partner": partner,
            "google_reserve_url": found.get("url") or reserve_link,
            "timezone": found.get("timezone"),
            "party_sizes": found.get("party_sizes") or [],
            "party_size_matched": found.get("party_size_matched"),
            "booking_limits": day_times.limits(min(sizes), max(sizes)) if (sizes := found.get("party_sizes")) else {},
            "availability_status": found.get("availability_status") or "unknown",
            "slot_available": found.get("slot_available"),
            "slots": slots,
        }
        if found.get("availability_reason"):
            result["availability_reason"] = found["availability_reason"]
        return result

    def availability_slots(
        self,
        venue: dict[str, Any],
        date: str,
        people: int = 2,
        locale: str = "en",
        *,
        time: str = "19:00",
        country: str | None = None,
    ) -> list[str]:
        lang = {"tw": "zh-TW", "cn": "zh-CN", "ja": "ja", "jp": "ja", "kr": "ko", "th": "th"}.get(
            (locale or "").strip().lower(), "en"
        )
        found = self.check_availability(venue, date, time=time, people=people, lang=lang, country=country)
        return [slot["time"] for slot in found.get("slots") or () if slot.get("time")]


def create_catalog() -> YelpCatalog:
    """Factory called by ``providers.registry``."""
    return YelpCatalog()

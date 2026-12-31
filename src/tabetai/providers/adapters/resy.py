"""Read-only Resy adapter exposing handoff links and optional API reads.

Public reads use the configured key or runtime web configuration.
Automated booking is intentionally absent.
"""

from __future__ import annotations

from typing import Any

from tabetai.domain.market_food import search_word
from tabetai.providers.adapters import day_times
from tabetai.providers.adapters.review_list import ReviewList
from tabetai.providers.transport.cooldown import optional

from tabetai.domain.venue import linked_listing
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.clients import resy as client


def restaurant_id(value: str | None) -> str | None:
    """Return ``"<location>/<slug>"`` or numeric Resy venue ID."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text.isdigit():
        return text
    parsed = client.parse_venue_url(text)
    if parsed:
        return f"{parsed[0]}/{parsed[1]}"
    return None


def booking_link(value: str | None, locale: str = "tw") -> str | None:
    """Return a canonical HTTPS Resy handoff URL without query secrets."""
    parsed = client.parse_venue_url(value)
    if not parsed:
        return None
    return client.canonical_url(parsed[0], parsed[1])


def _format_address(location: dict[str, Any] | None) -> str | None:
    if not isinstance(location, dict):
        return None
    first, second = (str(location.get(key) or "") for key in ("address_1", "address_2"))
    number = first.split(" ")[0]
    if number.isdigit() and second.split(" ")[0] == number:
        second = ""  # the same street written out again
    parts = [
        first,
        second,
        location.get("neighborhood"),
        location.get("locality"),
        location.get("region"),
        location.get("postal_code"),
        location.get("country"),
    ]
    text = ", ".join(p.strip() for p in parts if isinstance(p, str) and p.strip())
    return text or None


def _normalize_venue(data: dict[str, Any]) -> dict[str, Any]:
    ids = data.get("id") if isinstance(data.get("id"), dict) else {}
    resy_id = ids.get("resy")
    location = data.get("location") if isinstance(data.get("location"), dict) else {}
    contact = data.get("contact") if isinstance(data.get("contact"), dict) else {}
    locale_info = data.get("locale") if isinstance(data.get("locale"), dict) else {}
    loc_slug = location.get("url_slug")
    venue_slug = data.get("url_slug")
    url = client.canonical_url(loc_slug, venue_slug) if isinstance(loc_slug, str) and isinstance(venue_slug, str) else None
    geo = location.get("geo") if isinstance(location.get("geo"), dict) else {}
    lat, lng = geo.get("lat") or location.get("latitude"), geo.get("lon") or location.get("longitude")
    content = data.get("content") if isinstance(data.get("content"), list) else []
    sections: dict[str, str] = {}
    for item in content:
        if isinstance(item, dict) and isinstance(item.get("name"), str) and isinstance(item.get("body"), str):
            text = item["body"].strip()
            if text:
                sections[item["name"]] = text
    body = sections.get("why_we_like_it") or sections.get("about") or next(iter(sections.values()), None)
    raters = data.get("rater") if isinstance(data.get("rater"), list) else []
    resy_rater = next(
        (r for r in raters if isinstance(r, dict) and r.get("name") == "Resy"),
        raters[0] if raters and isinstance(raters[0], dict) else {},
    )
    images = [u for u in (data.get("images") or []) if isinstance(u, str) and u]
    return {
        "provider": "resy",
        "provider_id": f"resy:{resy_id}" if resy_id is not None else None,
        "resy_id": resy_id,
        "google_place_id": ids.get("google"),
        "name": data.get("name"),
        "cuisine": data.get("type"),
        "price_range_id": data.get("price_range_id"),
        "price_text": _price_text(data.get("price_range_id")),
        "rating": resy_rater.get("score"),
        "rating_scale": resy_rater.get("scale"),
        "reviews": resy_rater.get("total"),
        "url": url,
        "address": _format_address(location),
        "telephone": contact.get("phone_number"),
        "website": contact.get("url") or None,
        "official_url": contact.get("url") or None,
        "menu_url": contact.get("menu_url") or None,
        "official_menu_url": contact.get("menu_url") or None,
        "menu_scope": "menu_link" if contact.get("menu_url") else "unavailable",
        "menu_status": "partial" if contact.get("menu_url") else "unavailable",
        "currency": locale_info.get("currency"),
        "time_zone": locale_info.get("time_zone"),
        "geo": {"lat": lat, "lng": lng} if lat and lng else None,
        "description": body,
        "need_to_know": sections.get("need_to_know"),
        "about": sections.get("about"),
        "min_party_size": data.get("min_party_size"),
        "max_party_size": data.get("max_party_size"),
        "awards": data.get("award") or [],
        "images": images,
        "hero_photo_urls": images,
        "photo_urls": images,
        "photo_url": images[0] if images else None,
    }


# Search uses proximity, so confirm the returned locality and region too.
# Each city: market, locality, region, slug, latitude, longitude, and the spellings that ask for it.
_CITIES = (
    ("US", "New York", "NY", "new-york-ny", 40.7128, -74.006,
     ("new york", "new york city", "new york, ny", "nyc", "紐約", "纽约", "ニューヨーク", "뉴욕")),
    ("US", "Los Angeles", "CA", "los-angeles-ca", 34.0522, -118.2437,
     ("los angeles", "los angeles, ca", "la", "洛杉磯", "洛杉矶", "ロサンゼルス", "로스앤젤레스")),
    ("US", "San Francisco", "CA", "san-francisco-ca", 37.7749, -122.4194,
     ("san francisco", "san francisco, ca", "舊金山", "旧金山", "三藩市", "サンフランシスコ", "샌프란시스코")),
    ("US", "Chicago", "IL", "chicago-il", 41.8781, -87.6298, ("chicago", "chicago, il", "芝加哥", "シカゴ", "시카고")),
    ("US", "Miami", "FL", "miami-fl", 25.7617, -80.1918, ("miami", "miami, fl", "邁阿密", "迈阿密", "マイアミ", "마이애미")),
    ("US", "Washington", "DC", "washington-dc", 38.9072, -77.0369, ("washington dc", "washington, dc", "washington d.c.", "華盛頓特區")),
    ("US", "Las Vegas", "NV", "las-vegas-nv", 36.1147, -115.1728,
     ("las vegas", "las vegas, nv", "拉斯維加斯", "拉斯维加斯", "ラスベガス", "라스베이거스")),
    ("US", "Seattle", "WA", "seattle-wa", 47.6097, -122.3331,
     ("seattle", "seattle, wa", "西雅圖", "西雅图", "シアトル", "시애틀")),
    ("US", "Boston", "MA", "boston-ma", 42.3555, -71.0565,
     ("boston", "boston, ma", "波士頓", "波士顿", "ボストン", "보스턴")),
    ("US", "San Diego", "CA", "san-diego-ca", 32.7157, -117.1611,
     ("san diego", "san diego, ca", "聖地牙哥", "圣地亚哥", "サンディエゴ", "샌디에이고")),
    ("US", "Honolulu", "HI", "honolulu-hi", 21.3069, -157.8583,
     ("honolulu", "honolulu, hi", "檀香山", "火奴魯魯", "ホノルル", "호놀룰루")),
    ("US", "Austin", "TX", "austin-tx", 30.2672, -97.7431,
     ("austin", "austin, tx", "奧斯汀", "奥斯汀", "オースティン", "오스틴")),
    ("US", "Atlanta", "GA", "atlanta-ga", 33.749, -84.388,
     ("atlanta", "atlanta, ga", "亞特蘭大", "亚特兰大", "アトランタ", "애틀랜타")),
    ("US", "Philadelphia", "PA", "philadelphia-pa", 39.9526, -75.1652,
     ("philadelphia", "philadelphia, pa", "費城", "费城", "フィラデルフィア", "필라델피아")),
    ("US", "Denver", "CO", "denver-co", 39.7392, -104.9903,
     ("denver", "denver, co", "丹佛", "デンバー", "덴버")),
    ("US", "Nashville", "TN", "nashville-tn", 36.1627, -86.7816,
     ("nashville", "nashville, tn", "納許維爾", "纳什维尔", "ナッシュビル", "내슈빌")),
    ("US", "New Orleans", "LA", "new-orleans-la", 29.9511, -90.0715,
     ("new orleans", "new orleans, la", "紐奧良", "新奥尔良", "ニューオーリンズ", "뉴올리언스")),
    ("US", "Houston", "TX", "houston-tx", 29.7604, -95.3698,
     ("houston", "houston, tx", "休士頓", "休斯敦", "ヒューストン", "휴스턴")),
    ("US", "Dallas/Fort Worth", "TX", "dallas-fort-worth-tx", 32.7767, -96.797,
     ("dallas", "dallas, tx", "達拉斯", "达拉斯", "ダラス", "댈러스")),
    ("US", "Portland", "OR", "portland-or", 45.5152, -122.6784,
     ("portland", "portland, or", "波特蘭", "波特兰", "ポートランド", "포틀랜드")),
    ("US", "Scottsdale", "AZ", "scottsdale-az", 33.4942, -111.9261,
     ("scottsdale", "scottsdale, az", "斯科茨代爾")),
    ("US", "Charleston", "SC", "charleston-sc", 32.7765, -79.9311,
     ("charleston", "charleston, sc", "查爾斯頓")),
    ("US", "Minneapolis", "MN", "minneapolis-mn", 44.9778, -93.265,
     ("minneapolis", "minneapolis, mn", "明尼亞波利斯", "明尼阿波利斯")),
    ("CA", "Toronto", "ON", "toronto-on", 43.6532, -79.3832,
     ("toronto", "toronto, on", "多倫多", "多伦多", "トロント", "토론토")),
    ("CA", "Montreal", "QC", "montreal-qc", 45.5019, -73.5674,
     ("montreal", "montréal", "montreal, qc", "蒙特婁", "蒙特利尔", "モントリオール", "몬트리올")),
    ("CA", "Vancouver", "BC", "vancouver-bc", 49.2827, -123.1207,
     ("vancouver", "vancouver, bc", "溫哥華", "温哥华", "バンクーバー", "밴쿠버")),
)
_COUNTRIES = {"US": "United States", "CA": "Canada"}
_CENTERS = {(market, name): city for market, *city, names in _CITIES for name in names}


def _price_text(band) -> str | None:
    return "$" * band if band in (1, 2, 3, 4) else None


class ResyCatalog(ReviewList):
    """Read-only ``VenueCatalog`` implementation for Resy."""

    def __init__(self, *, api_key: str | None = None, opener=None):
        self._api_key = api_key
        self._opener = opener

    def restaurant_id(self, url: str) -> str | None:
        return restaurant_id(url)

    def booking_link(self, url: str, locale: str = "tw") -> str | None:
        return booking_link(url, locale)

    def search(self, query: SearchQuery) -> list[dict[str, Any]]:
        """Return venues only. Collections are separate editorial metadata."""
        market = "US" if query.market == "JP" else query.market  # a named provider with no country given
        center = _CENTERS.get((market, (query.area or "").strip().casefold()))
        if not center:
            raise ValueError("Resy venue search supports: " + ", ".join(city[1] for city in _CITIES))
        city, state, slug, lat, lng = center
        text = (query.keyword or " ".join(query.dish) or search_word(query.genre, "US") or "").strip()
        hits = client.search_venues(text, lat, lng, query.limit, api_key=self._api_key, opener=self._opener)
        rows = {}
        for hit in hits:
            location = hit.get("location") or {}
            if (hit.get("country") != _COUNTRIES[market] or hit.get("region") != state
                    or (hit.get("locality") or "").split(",")[0].strip() != city
                    or location.get("url_slug") != slug):
                continue
            row = _normalize_venue(hit)
            if not row["url"] or not row["name"] or not row["resy_id"]:
                continue
            rating = hit.get("rating") or {}
            geo = hit.get("_geoloc") or {}
            tags = hit.get("cuisine") or []
            if isinstance(tags, str):
                tags = [tags]
            row.update(categories=tags, cuisine=next(iter(tags), None), neighborhood=hit.get("neighborhood"),
                       geo={"lat": geo["lat"], "lng": geo["lng"]} if geo.get("lat") and geo.get("lng") else None,
                       rating=rating.get("average"), reviews=rating.get("count"))
            if not isinstance(row["rating"], (int, float)) or not 0 < row["rating"] <= 5:
                row["rating"] = None
            else:
                row["rating"] = round(row["rating"], 2)
            if not isinstance(row["reviews"], int) or row["reviews"] < 0:
                row["reviews"] = None
            rows.setdefault(row["resy_id"], row)
        return list(rows.values())[:query.limit]

    @staticmethod
    def supports_area(market, area):
        return (market, (area or "").strip().casefold()) in _CENTERS

    def listing(self, query):
        if query.market not in _COUNTRIES:
            raise ValueError("Resy discovery requires US or CA")
        return self.candidates(self.search(query), query, {"resy.com", "www.resy.com"})

    def collections(self, query):
        """List Resy city collections when ``area`` matches a Resy ``location_id``."""
        location_id = (query.area or "").strip().lower()
        if not location_id:
            return []
        raw = client.collections(location_id, api_key=self._api_key, opener=self._opener)
        rows = raw.get("collections") if isinstance(raw, dict) else raw
        if not isinstance(rows, list):
            return []
        limit = max(1, int(query.limit or 10))
        keyword = (query.keyword or "").strip().lower()
        results: list[dict[str, Any]] = []
        for item in rows:
            if not isinstance(item, dict):
                continue
            name = item.get("name") or (item.get("info") or {}).get("name") or ""
            if keyword and keyword not in name.lower():
                continue
            results.append(
                {
                    "provider": "resy",
                    "id": item.get("id"),
                    "name": name,
                    "location_id": location_id,
                    "type": "collection",
                }
            )
            if len(results) >= limit:
                break
        return results

    def counterpart(self, place: dict[str, Any], market: str, locale: str = "tw") -> dict[str, Any] | None:
        """The Resy page for a restaurant via its official or ``resy_url`` link.

        Uses ``RESY_API_KEY`` when set or runtime public web key discovery from
        ``resy.com``; falls back to link-only if key discovery fails.
        """
        url = booking_link(place.get("official_url")) or booking_link(place.get("resy_url"))
        if not url:
            return None
        try:
            found = self.detail(url, locale)
        except client.ResyConfigError:
            found = {}
        if found and not linked_listing(place, found):
            return None
        return {**found, "provider": "resy", "name": found.get("name") or place["name"], "url": found.get("url") or url,
                "rating": round(found["rating"], 1) if found.get("rating") else None,
                "price_text": found.get("price_text"),
                "official_menu_url": found.get("menu_url"), "photo_urls": found.get("images") or []}

    def seats(self, page: dict[str, Any], day: str, people: int, clock: str) -> list[str]:
        """Start times on sale that day for a page from `counterpart`."""
        return self._times(page["resy_id"], day, people) if page.get("resy_id") else []

    def _times(self, ident, day: str, people: int) -> list[str]:
        raw = client.find_slots(ident, day=day, party_size=people, api_key=self._api_key, opener=self._opener)
        venues = (raw.get("results") or {}).get("venues") or []
        starts = [(slot.get("date") or {}).get("start") or "" for venue in venues for slot in venue.get("slots") or []]
        return sorted({start[11:16] for start in starts if start.startswith(day)})

    search_shows_times = False

    def day_times(self, venue: dict[str, Any], day: str, people: int) -> tuple[list[str], str | None]:
        """Start times on sale for this party size, or why there are none. A failed read raises."""
        return self.day_answer(venue, day, people)[:2]

    def day_answer(self, venue: dict[str, Any], day: str, people: int) -> tuple[list[str], str | None, str | None]:
        """`day_times`, and the last day on sale when this day comes after it."""
        target = str(venue.get("url") or venue.get("id") or "")
        ident = venue.get("resy_id") or (target if target.isdigit() else self.detail(target)["resy_id"])
        if not ident:
            return [], None, None
        if times := self._times(ident, day, people):
            return times, None, None

        def state(party):
            calendar, _ = optional(lambda: client.calendar(ident, start_date=day, end_date=day, num_seats=party,
                                                           api_key=self._api_key, opener=self._opener), {})
            states = [(row.get("inventory") or {}).get("reservation") for row in calendar.get("scheduled") or [] if row.get("date") == day]
            return next(iter(states), None), calendar.get("last_calendar_day")
        found, last = state(people)
        if last and day > last:
            return [], "not_open_yet", last
        if found == "sold-out":
            return [], day_times.other_party(people, lambda two: state(two)[0] == "available") or "sold_out", None
        return [], "closed" if found == "closed" else None, None

    def availability_slots(self, venue: dict[str, Any], date: str, people: int = 2, locale: str = "tw") -> list[str]:
        return self.day_times(venue, date, people or 2)[0]

    def detail(self, url: str, locale: str = "tw") -> dict[str, Any]:
        parsed = client.parse_venue_url(url)
        if not parsed:
            raise ValueError(f"Not a valid Resy venue URL: {url!r}")
        loc_slug, venue_slug = parsed
        data = client.venue(venue_slug, loc_slug, api_key=self._api_key, locale=locale, opener=self._opener)
        return _normalize_venue(data)

    def enrich(
        self,
        venue: dict[str, Any],
        locale: str = "tw",
        *,
        include_gallery: bool = True,
        meal: str | None = None,
        menu_mode: str = "always",
    ) -> dict[str, Any]:
        url = venue.get("url")
        if not isinstance(url, str) or not url:
            raise ValueError("venue must include a Resy url")
        info = self.detail(url, locale)
        if not include_gallery:
            info.pop("images", None)
        return info

    def menus(self, venue: dict[str, Any], locale: str = "tw", info: dict | None = None) -> dict:
        data = info if isinstance(info, dict) and "menu_status" in info else self.detail(venue["url"], locale)
        link = data.get("menu_url")
        return {"menu": [], "menu_url": link, "official_menu_url": link,
                "menu_scope": "menu_link" if link else "unavailable",
                "menu_status": "partial" if link else "unavailable"}

    def gallery(self, venue: dict[str, Any], locale: str = "tw", *, categories=(1, 3, 4)) -> dict[str, Any]:
        url = venue.get("url")
        if not isinstance(url, str) or not url:
            raise ValueError("venue must include a Resy url")
        info = self.detail(url, locale)
        photos = info.get("images") or []
        return {"provider": "resy", "url": info.get("url") or url, "photos": photos, "count": len(photos)}


def booking_check(args, *, catalog: ResyCatalog | None = None) -> dict[str, Any]:
    return day_times.booking_check(args, catalog or ResyCatalog(), "resy")


def create_catalog() -> ResyCatalog:
    """Factory called by ``providers.registry``."""
    return ResyCatalog()

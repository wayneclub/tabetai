"""Read-only Grab Dine Out adapter covering SG, MY, TH, ID, PH, and VN.

Uses Grab Dine Out's public HTML / Next.js RSC pages (``dineout.grab.com``)
to provide search, sorting, filtering, images,
menus (PDF / set menus), opening hours, reviews, and voucher/deal info.
It never submits, edits, or cancels reservations.
"""

from __future__ import annotations

from urllib.parse import urlsplit

import html as html_lib
import re
from typing import Any

from tabetai.domain.venue import similar_name
from tabetai.ports.catalog import SearchQuery
from tabetai.providers.adapters import day_times
from tabetai.providers.adapters.review_list import ReviewList
from tabetai.providers.adapters.list_workflow import (
    BY_RATING, BY_REVIEWS, genre_mark, known_menu, limit, order, ranked, target_of,
)
from tabetai.providers.clients import chope, grab_dineout as client
from tabetai.providers.clients import listing
from tabetai.providers.transport.cooldown import optional

_PAGE_SIZE = 10
_BROAD_CUISINE_TERMS = frozenset({
    "japanese", "korean", "chinese", "thai", "vietnamese", "indian", "italian",
    "french", "indonesian", "filipino", "western", "buffet", "seafood", "halal",
    "vegetarian", "vegan", "hotpot", "hot pot", "dim sum", "cafe", "café",
    "brunch", "steak", "bbq", "grill", "korean bbq", "kbbq",
    "日本料理", "日式", "韓國", "韓式", "韓料", "中餐", "中式", "泰式", "泰國",
    "越南", "越式", "印度", "義大利", "義式", "法式", "法國", "印尼", "菲律賓",
    "西式", "西餐", "吃到飽", "自助餐", "放題", "海鮮", "清真", "哈拉",
    "素食", "蔬食", "火鍋", "飲茶", "港點", "點心", "咖啡", "早午餐", "牛排",
    "燒烤", "烤肉", "燒肉", "韓式烤肉", "韓國烤肉", "韓式燒肉",
    "อาหารญี่ปุ่น", "อาหารเกาหลี", "อาหารจีน", "อาหารไทย", "อาหารอินเดีย",
    "อาหารทะเล", "บุฟเฟ่ต์", "บุฟเฟต์", "หม้อไฟ", "คาเฟ่", "ฮาลาล", "มังสวิรัติ",
    "masakan jepang", "masakan korea", "masakan cina", "masakan indonesia",
    "masakan india", "masakan barat", "makanan laut", "bufet", "prasmanan", "kafe",
    "món nhật", "món hàn", "món hoa", "món thái", "món việt", "món ý", "món pháp",
    "món chay", "hải sản", "lẩu", "cà phê",
    "韓国", "中華", "イタリアン", "フレンチ", "シーフード", "カフェ", "ビュッフェ", "食べ放題",
    "한식", "중식", "양식", "해산물", "뷔페", "카페", "비건",
})
_DAY_SHORT = {
    "monday": "Mon",
    "tuesday": "Tue",
    "wednesday": "Wed",
    "thursday": "Thu",
    "friday": "Fri",
    "saturday": "Sat",
    "sunday": "Sun",
}
_PRICE_LEN_RE = re.compile(r"^\$+$")


def restaurant_id(value: str | None) -> str | None:
    """Return the Grab Dine Out merchant id extracted from ``value``."""
    return client.restaurant_id(value)


def booking_link(value: str | None, locale: str | None = None) -> str | None:
    """Return the canonical HTTPS Grab Dine Out URL, optionally localized."""
    return client.restaurant_url(value, locale=locale)


def _split_cuisines(value: Any) -> list[str]:
    if isinstance(value, list):
        items = [str(v).strip() for v in value if isinstance(v, str) and v.strip()]
    elif isinstance(value, str):
        items = [part.strip() for part in value.split(",") if part.strip()]
    else:
        return []
    deduped: list[str] = []
    for item in items:
        if item not in deduped:
            deduped.append(item)
    return deduped


def _clean_address(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    parts = [part.strip() for part in value.split(",") if part.strip()]
    deduped: list[str] = []
    seen_units: set[str] = set()
    for part in parts:
        key = part.casefold()
        if deduped and deduped[-1].casefold() == key:
            continue
        # Collapse repeated street/postal fragments appended by Grab JSON-LD.
        if key in seen_units and (any(ch.isdigit() for ch in part) or len(part) > 12):
            continue
        deduped.append(part)
        seen_units.add(key)
    return ", ".join(deduped) or None


def _price_tag(value: Any) -> str | None:
    if isinstance(value, str) and _PRICE_LEN_RE.fullmatch(value.strip()):
        return value.strip()
    return None


def _price_level(value: Any) -> int | None:
    tag = _price_tag(value)
    return len(tag) if tag else None


def _geo(data: Any) -> dict[str, float] | None:
    if not isinstance(data, dict):
        return None
    lat = data.get("latitude", data.get("lat"))
    lng = data.get("longitude", data.get("lng"))
    return listing.point(lat, lng)


def _format_hours(opening_hours: Any) -> str | None:
    if not isinstance(opening_hours, dict):
        return None
    days = opening_hours.get("day_hours")
    if not isinstance(days, list):
        return None
    parts: list[str] = []
    for entry in days:
        if not isinstance(entry, dict):
            continue
        day_raw = str(entry.get("day") or "").strip().casefold()
        day = _DAY_SHORT.get(day_raw, str(entry.get("day") or "").strip())
        if not day:
            continue
        if entry.get("is_open") is False:
            parts.append(f"{day} Closed")
        elif entry.get("open_time"):
            start = str(entry["open_time"]).strip()
            end = str(entry.get("close_time") or "").strip()
            span = f"{start}-{end}" if end and "-" not in start else start
            parts.append(f"{day} {span}")
    return " / ".join(parts) or None


def _extract_deals(row: dict[str, Any]) -> list[dict[str, Any]]:
    deals: list[dict[str, Any]] = []
    badge_data = row.get("badgeData")
    if isinstance(badge_data, dict):
        for item in badge_data.get("instantDeals") or []:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            discount = str(item.get("discount") or "").strip()
            if title or discount:
                deals.append({
                    "title": title or discount,
                    "discount": discount or None,
                    "subtitle": str(item.get("subtitle") or "").strip() or None,
                    "voucher_id": item.get("voucherID"),
                    "type": "instant_deal",
                })
    for item in row.get("voucher_details") or []:
        if not isinstance(item, dict):
            continue
        price = (item.get("price") or {}).get("amount_display") if isinstance(item.get("price"), dict) else None
        orig = (item.get("original_price") or {}).get("amount_display") if isinstance(item.get("original_price"), dict) else None
        title = str(item.get("title") or "").strip()
        if title:
            deals.append({
                "title": title,
                "discount": item.get("discount"),
                "description": str(item.get("description") or "").strip() or None,
                "price": price,
                "original_price": orig,
                "type": "voucher",
            })
    return deals


def _extract_menu(menu_info: Any) -> tuple[list[dict[str, Any]], list[str], str]:
    """Return ``(menu_entries, menu_files, status)`` from RSC ``menu_info``."""
    entries: list[dict[str, Any]] = []
    files: list[str] = []
    if not isinstance(menu_info, dict):
        return entries, files, "unavailable"
    dine_menus = menu_info.get("dineOutMenus")
    if not isinstance(dine_menus, list):
        return entries, files, "unavailable"
    for item in dine_menus:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        item_files: list[str] = []
        for fobj in item.get("files") or []:
            if not isinstance(fobj, dict):
                continue
            furl = client.photo_url(fobj.get("url"))
            if furl:
                item_files.append(furl)
                if furl not in files:
                    files.append(furl)
        if title or item_files:
            entries.append({
                "name": title or "Menu",
                "url": item_files[0] if item_files else None,
                "files": item_files,
            })
    status = "partial" if files else "unavailable"
    return entries, files, status


def _normalize_row(raw: dict[str, Any], *, area: str | None = None, market: str | None = None) -> dict[str, Any]:
    ident = str(raw.get("id") or "")
    url = raw.get("_url") or client.restaurant_url(raw.get("url"))
    name = html_lib.unescape(str(raw.get("name") or "")).strip() or None
    categories = _split_cuisines(raw.get("cuisine"))
    rating_val = client.parse_rating(raw.get("rating"))
    reviews_val = listing.count(raw.get("voteCount") if raw.get("voteCount") is not None else raw.get("reviewCount"))
    price = _price_tag(raw.get("priceTag"))
    cover = client.photo_url(raw.get("imageUrl"))
    resolved_area = area or raw.get("_area")
    cuisine_first = categories[0] if categories else None
    out: dict[str, Any] = {
        "provider": "grab_dineout",
        "provider_id": f"grab_dineout:{ident}" if ident else None,
        "id": ident or None,
        "name": name,
        "url": url,
        "rating": rating_val,
        "reviews": reviews_val,
        "price_range": price,
        "categories": categories,
        "cuisine": cuisine_first,
        "area_genre": listing.area_genre(resolved_area, categories),
        "address": raw.get("address") or None,
        "telephone": None,
        "geo": _geo(raw.get("latlng")),
        "photo_url": cover,
        "reviews_recent": [],
    }
    if raw.get("chope_merchant_id"):
        out["chope_merchant_id"] = raw["chope_merchant_id"]
    mkt = (market or raw.get("_market") or "").upper()
    if mkt:
        out["market"] = mkt
    voucher_count = raw.get("voucherCount")
    if isinstance(voucher_count, int) and voucher_count > 0:
        out["voucher_count"] = voucher_count
    badge_text = raw.get("badgeText")
    if isinstance(badge_text, str) and badge_text.strip():
        out["deal_badge"] = badge_text.strip()
    deals = _extract_deals(raw)
    if deals:
        out["deals"] = deals
    return out


def _plain_name(name: str | None) -> str:
    """Map names may go on with advertising: "Hanare | Intermark Mall | Omakase"."""
    return re.split(r"[|｜]", name or "")[0].strip()


def _matches_keyword(row: dict[str, Any], keyword: str | None) -> bool:
    if not keyword or not keyword.strip():
        return True
    tokens = [tok for tok in re.split(r"[\s,、/]+", keyword.strip()) if tok]
    if not tokens:
        return True
    haystack = " ".join(
        part for part in (
            row.get("name") or "",
            row.get("cuisine") or "",
            " ".join(row.get("categories") or ()),
            row.get("deal_badge") or "",
        ) if part
    )
    return all(listing.contains(haystack, tok) for tok in tokens)


def _sort_rows(rows: list[dict[str, Any]], query: SearchQuery) -> list[dict[str, Any]]:
    mode = order(query)
    if mode in ("price_low", "price_asc"):
        return sorted(rows, key=lambda r: (_price_level(r.get("price_range")) is None, _price_level(r.get("price_range")) or 99, -(r.get("rating") or 0)))
    if mode in ("price_high", "price_desc"):
        return sorted(rows, key=lambda r: (_price_level(r.get("price_range")) is not None, _price_level(r.get("price_range")) or 0, r.get("rating") or 0), reverse=True)
    if mode in ("discount", "deals"):
        return sorted(rows, key=lambda r: (bool(r.get("deal_badge") or r.get("voucher_count")), r.get("voucher_count") or 0, r.get("rating") or 0), reverse=True)
    return ranked(rows, query)


def _normalize_review(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "rating": client.parse_rating(item.get("rating")),
        "author": str(item.get("avatarTitle") or "").strip() or None,
        "created_at": str(item.get("postedAt") or "").strip() or None,
        "excerpt": str(item.get("description") or "").strip() or None,
    }


def _collect_photos(parsed: dict[str, Any]) -> list[str]:
    photos: list[str] = []

    def add(value: Any) -> None:
        cleaned = client.photo_url(value)
        if cleaned and cleaned not in photos:
            photos.append(cleaned)

    schema = parsed.get("schema") if isinstance(parsed.get("schema"), dict) else {}
    image = schema.get("image")
    if isinstance(image, list):
        for item in image:
            add(item)
    else:
        add(image)
    for item in parsed.get("display_photos") or []:
        add(item)
    for voucher in parsed.get("voucher_details") or []:
        if isinstance(voucher, dict):
            add(voucher.get("image_url"))
    return photos


_BALI_LNG = 114.4  # Bali is an hour ahead of Jakarta


class GrabDineOutCatalog(ReviewList):
    """Read-only Grab Dine Out catalog across SG, MY, TH, ID, PH, and VN."""

    menus_apart = False

    def __init__(self, opener=None):
        self._opener = opener

    def supports_area(self, market: str, area: str | None = None) -> bool:
        return client.supports_area(market, area)

    @staticmethod
    def directory_url_matches(url, market, area):
        return urlsplit(url).path.lstrip("/").partition("/")[0].upper() == market

    detail_has_photos = True

    def restaurant_id(self, value: str | None) -> str | None:
        return restaurant_id(value)

    def booking_link(self, value: str | None, locale: str = "en") -> str | None:
        return booking_link(value, locale=locale)

    def _market(self, query: SearchQuery) -> str | None:
        return client.normalize_market(query.market)

    def _plan(self, query: SearchQuery, market: str) -> tuple[str | None, str | None]:
        area_slug = client.resolve_area_slug(market, query.area)
        cuisine_slug = client.resolve_cuisine_slug(market, query.genre, query.keyword)
        if not cuisine_slug and not area_slug:
            area_slug = client.default_area_slug(market)
        return area_slug, cuisine_slug

    def _keyword_filter(self, query: SearchQuery, cuisine_slug: str | None) -> str | None:
        if not query.keyword or not query.keyword.strip():
            return None
        low = query.keyword.strip().casefold()
        if cuisine_slug and (low in _BROAD_CUISINE_TERMS or query.keyword.strip() in _BROAD_CUISINE_TERMS):
            return None
        return query.keyword

    def _admit(self, raw: dict[str, Any], query: SearchQuery, *, area: str | None, market: str, keyword_filter: str | None) -> dict[str, Any] | None:
        row = _normalize_row(raw, area=area, market=market)
        if not row.get("name") or not row.get("url"):
            return None
        if not listing.passes_rating(row, query.min_rating):
            return None
        if keyword_filter and not _matches_keyword(row, keyword_filter):
            return None
        return row

    def search(self, query: SearchQuery) -> list[dict[str, Any]]:
        """Places of the area, else the ones that the site finds by this name anywhere in the country."""
        return self._browse(query) or self._named(query)

    def by_name(self, query: SearchQuery) -> list[dict[str, Any]]:
        """Every place that the site finds by this name, in one request. The address tells the branches apart."""
        market, name = self._market(query), _plain_name(query.keyword)
        if not market or not name or (query.area and not client.supports_area(market, query.area)):
            return []
        rows = [self._admit(raw, query, area=None, market=market, keyword_filter=None) for raw in client.find_places(
            market, name, lang=client.resolve_lang(market, query.locale), opener=self._opener)]
        return [row for row in rows if row]

    def _named(self, query: SearchQuery) -> list[dict[str, Any]]:
        name = _plain_name(query.keyword)
        return [row for row in self.by_name(query) if similar_name(row["name"], name) or _matches_keyword(row, name)][:limit(query)]

    def _browse(self, query: SearchQuery) -> list[dict[str, Any]]:
        market = self._market(query)
        if not market:
            return []
        if query.area and not client.supports_area(market, query.area):
            return []
        area_slug, cuisine_slug = self._plan(query, market)
        lang = client.resolve_lang(market, query.locale)
        want = limit(query)
        fetch_target = want * (3 if order(query) in BY_RATING | BY_REVIEWS | {"price_low", "price_high", "discount", "deals"} else 1)
        first = max(1, int(query.start_page or 1))
        max_pages = 3
        mark = genre_mark(query) if cuisine_slug else {}
        keyword_filter = self._keyword_filter(query, cuisine_slug)

        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        for page in range(first, first + max_pages):
            raw_rows = client.fetch_list(
                market,
                area_slug=area_slug,
                cuisine_slug=cuisine_slug,
                page=page,
                lang=lang,
                opener=self._opener,
            )
            if not raw_rows:
                break
            for raw in raw_rows:
                row = self._admit(raw, query, area=query.area or area_slug, market=market, keyword_filter=keyword_filter)
                if not row:
                    continue
                key = row.get("id") or row["url"]
                if key in seen:
                    continue
                seen.add(key)
                if mark:
                    row.update(mark)
                rows.append(row)
            if len(raw_rows) < _PAGE_SIZE or len(rows) >= fetch_target:
                break

        return _sort_rows(rows, query)[:want]

    def listing(self, query: SearchQuery) -> list[dict[str, Any]]:
        rows = self._browse(query)
        return self.candidates(rows, query, {"dineout.grab.com", "www.dineout.grab.com"}) if rows else []

    def listing_page(self, query: SearchQuery, page: int = 1) -> tuple[list[dict[str, Any]], int]:
        market = self._market(query)
        if not market or (query.area and not client.supports_area(market, query.area)):
            return [], 0
        area_slug, cuisine_slug = self._plan(query, market)
        lang = client.resolve_lang(market, query.locale)
        keyword_filter = self._keyword_filter(query, cuisine_slug)
        raw_rows = client.fetch_list(
            market,
            area_slug=area_slug,
            cuisine_slug=cuisine_slug,
            page=max(1, int(page)),
            lang=lang,
            opener=self._opener,
        )
        rows = []
        for raw in raw_rows:
            row = self._admit(raw, query, area=query.area or area_slug, market=market, keyword_filter=keyword_filter)
            if row:
                rows.append(row)
        if cuisine_slug:
            for row in rows:
                row.update(genre_mark(query))
        last = min(3, page + int(len(raw_rows) >= _PAGE_SIZE))
        return self.candidates(_sort_rows(rows, query), query, {"dineout.grab.com", "www.dineout.grab.com"}), last

    def detail(self, target: str | dict[str, Any], locale: str | None = None) -> dict[str, Any]:
        url = target.get("url") if isinstance(target, dict) else target
        if not isinstance(url, str) or not url.strip():
            raise ValueError("venue must include url")
        parsed = client.fetch_detail(url, opener=self._opener, locale=locale)
        schema = parsed.get("schema") if isinstance(parsed.get("schema"), dict) else {}
        addr_obj = schema.get("address") if isinstance(schema.get("address"), dict) else {}
        agg = schema.get("aggregateRating") if isinstance(schema.get("aggregateRating"), dict) else {}
        categories = _split_cuisines(schema.get("servesCuisine"))
        photos = _collect_photos(parsed)
        menu_entries, menu_files, menu_status = _extract_menu(parsed.get("menu_info"))
        raw_reviews = parsed.get("reviews") if isinstance(parsed.get("reviews"), list) else []
        reviews = [_normalize_review(item) for item in raw_reviews if isinstance(item, dict)]
        deals = _extract_deals(parsed)

        ident = parsed.get("id")
        info: dict[str, Any] = {
            "provider": "grab_dineout",
            "provider_id": f"grab_dineout:{ident}" if ident else None,
            "id": ident,
            "name": html_lib.unescape(str(schema.get("name") or "")).strip() or None,
            "url": parsed.get("url"),
            "description": str(schema.get("description") or "").strip() or None,
            "rating": client.parse_rating(agg.get("ratingValue")),
            "reviews": listing.count(agg.get("reviewCount")),
            "price_range": _price_tag(schema.get("priceRange")),
            "categories": categories,
            "cuisine": categories[0] if categories else None,
            "area_genre": listing.area_genre(None, categories),
            "address": _clean_address(addr_obj.get("streetAddress")),
            "telephone": str(schema.get("telephone") or "").strip() or None,
            "geo": _geo(schema.get("geo")) or _geo(parsed.get("latlng")),
            "opening_hours": _format_hours(parsed.get("opening_hours")),
            "photo_url": photos[0] if photos else None,
            "photos": photos,
            "hero_photo_urls": photos[:5],
            # DineOutMenus contains document labels, not individually priced dishes.
            "menu": [],
            "dishes": [],
            "menu_links": [entry for entry in menu_entries if entry["files"]],
            "menu_files": menu_files,
            "menu_photos": [url for url in menu_files if urlsplit(url).path.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))],
            "menu_scope": "menu_link" if menu_files else "unavailable",
            "menu_status": menu_status,
            "reviews_recent": reviews[:5],
            "reviews_read": reviews,
            "deals": deals,
            "accepts_reservations": str(schema.get("acceptsReservations")).lower() == "true",
        }
        info["hours"] = info["opening_hours"]
        if info["accepts_reservations"]:
            info["booking_url"] = info["url"]
        if menu_files:
            info["menu_url"] = menu_files[0]
        if parsed.get("chope_merchant_id"):
            info["chope_merchant_id"] = parsed["chope_merchant_id"]
        if parsed.get("deals_summary_title"):
            info["deal_badge"] = parsed["deals_summary_title"]
        return info

    search_shows_times = False
    days_probed = 1  # each day reads the page and its hours

    def _chope_page(self, venue: Any) -> tuple[str | None, str | None, bool]:
        """The Chope booking id that the page names, the city of its clock, and whether the place takes bookings."""
        known = isinstance(venue, dict) and venue.get("url") and venue.get("chope_merchant_id")  # from the search by name
        page = venue if known else self.detail(target_of(venue, "url") if isinstance(venue, dict) else venue)
        rid, country = page.get("chope_merchant_id"), urlsplit(page["url"]).path.split("/")[1].upper()
        lng = (page.get("geo") or {}).get("lng")
        city = {"SG": "singapore", "MY": "singapore", "TH": "bangkok", "VN": "bangkok",  # one clock for each pair
                "ID": "bali" if lng and lng > _BALI_LNG else "jakarta"}.get(country)
        return rid, chope.clock_city(rid) or city, bool(known or page["accepts_reservations"])

    def _day(self, venue: Any, day: str, people: int) -> tuple[list[str], str | None, str | None]:
        rid, city, accepts = self._chope_page(venue)
        if not rid or not city:
            return [], None if accepts else "no_online_booking", None

        def times_for(party):
            return sorted({slot["time"] for slot in chope.get_times(rid, day, city=city, adults=party, opener=self._opener)})
        times = times_for(people or 2)  # without a time the day may be full or not on sale
        return times, None if times else day_times.other_party(people or 2, times_for), chope.booking_url(rid)

    def day_times(self, venue: dict[str, Any], day: str, people: int) -> tuple[list[str], str | None]:
        """Start times on sale, or why there are none. Grab sells the tables that Chope keeps for the place."""
        return self._day(venue, day, people)[:2]

    def seats(self, page: dict[str, Any], day: str, people: int, clock: str) -> list[str]:
        return self.seats_answer(page, day, people, clock)[0]

    def seats_answer(self, page: dict[str, Any], day: str, people: int, clock: str) -> tuple[list[str], str | None]:
        return self.day_times(page, day, people)[:2]

    def availability_slots(self, venue: dict[str, Any], date: str, people: int = 2, locale: str = "en") -> list[str]:
        return self.day_times(venue, date, people)[0]

    def menu(self, venue: dict[str, Any], locale: str = "en") -> dict[str, Any]:
        cached = known_menu(venue, "menu_files", "menu_links")
        if cached is not None:
            return dict(cached, menu_url=venue.get("menu_url"),
                        **{k: venue[k] for k in ("menu_scope", "menu_source") if k in venue})
        info = self.detail(target_of(venue, "url"), locale=locale)
        return {
            "dishes": info.get("dishes") or [],
            "menu": info.get("menu") or [],
            "menu_url": info.get("menu_url"),
            "menu_files": info.get("menu_files") or [],
            "menu_links": info.get("menu_links") or [],
            "menu_photos": info.get("menu_photos") or [],
            "menu_scope": info.get("menu_scope") or "unavailable",
            "menu_status": info.get("menu_status") or "unavailable",
        }

    def menus(self, venue, locale="en", info=None):
        return self.menu(info if info and info.get("menu") is not None else venue, locale)

    def gallery(self, venue: dict[str, Any], locale: str = "en", *, categories=(1, 3, 4)) -> dict[str, Any]:
        url = target_of(venue, "url")
        info = self.detail(url, locale=locale)
        return {"url": info["url"], "photos": info.get("photos") or []}

    def enrich(self, venue: dict[str, Any], locale: str = "en", *, include_gallery=True, menu_mode="always", meal=None, want_gallery=None) -> dict[str, Any]:
        url = target_of(venue, "url")
        info, ok = optional(lambda: self.detail(url, locale=locale), None)
        if not ok or not info:
            return dict(venue, menu_status="partial" if venue.get("menu_url") else "unavailable",
                        menu_scope="menu_link" if venue.get("menu_url") else "unavailable")
        merged = {**venue}
        for key, value in info.items():
            if value is not None and value != [] and value != "":
                merged[key] = value
            elif key not in merged:
                merged[key] = value
        if not (include_gallery if want_gallery is None else want_gallery):
            merged.pop("photos", None)
        return merged

    def identity(self, row: dict[str, Any], locale: str = "en") -> dict[str, Any]:
        if row.get("geo") and row.get("address"):
            return {
                "geo": row.get("geo"),
                "address": row.get("address"),
                "telephone": row.get("telephone"),
            }
        url = row.get("url")
        if not url:
            return {}
        info = self.detail(url, locale=locale)
        return {
            "geo": info.get("geo"),
            "address": info.get("address"),
            "telephone": info.get("telephone"),
        }


def booking_check(args, *, catalog: GrabDineOutCatalog | None = None) -> dict[str, Any]:
    """The tables of one day. The form is the one on Chope's own page, which needs no app."""
    catalog, forms = catalog or GrabDineOutCatalog(), []

    class Read:
        restaurant_id, booking_link = staticmethod(catalog.restaurant_id), staticmethod(catalog.booking_link)

        @staticmethod
        def day_times(venue, day, people):
            known = getattr(args, "matched", None) or {}
            times, why, form = catalog._day({**known, **venue}, day, people)
            forms.append(form)
            return times, why

    found = day_times.booking_check(args, Read, "grab_dineout")
    if form := forms[0]:
        found.update(form_url=form, slots=[{**slot, "form_url": form} for slot in found["slots"]], guest_booking=True, account_required=False)
    return found


def create_catalog(opener=None) -> GrabDineOutCatalog:
    return GrabDineOutCatalog(opener=opener)

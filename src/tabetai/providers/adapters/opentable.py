"""Read-only OpenTable (opentable.jp) provider via BrowserSession GraphQL persisted queries.

Booking stays on Muse's built-in OpenTable connector or the official web page; this module
never submits, modifies, or cancels reservations.
"""

import json
import re
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from urllib.error import HTTPError
from functools import partial
from datetime import date as _date, timedelta

from tabetai.domain.context_evidence import native_locality, native_menu_title
from tabetai.domain.review_distribution import NATIVE_HISTOGRAM, native_histogram, histogram_eligible
from tabetai.domain.review_integrity import audit as audit_reviews
from tabetai.domain.review_capture import sample_capture
from tabetai.domain.review_topics import for_venue as venue_topics
from tabetai.domain.review_aspects import native_aspects
from tabetai.domain.review_observation import branch_key
from tabetai.domain.spend import normalize_price, overlaps
from tabetai.domain.market_directory import MARKET_DIRECTORY
from tabetai.domain.market_food import search_word
from tabetai.domain.cuisines import CUISINES, cuisine_id
from tabetai.domain.values import utc_now_iso as _utc_now_iso
from tabetai.domain.venue import SAME_SPOT_M, distance_m, linked_listing, related_names, same_listing
from tabetai.ports.catalog import SearchQuery, VenueCatalog
from tabetai.providers.clients import google_places
from tabetai.providers.opentable_links import ALLOWED_WEB_HOSTS, _RID_RE, _host_for, booking_link, restaurant_id
from tabetai.providers.adapters.day_times import REASONS
from tabetai.providers.geography.places import area_point, exact_point
from tabetai.providers.geography.tabelog_areas import area_path
from tabetai.providers.transport import browser_http
from tabetai.providers.transport.cooldown import optional
from tabetai.providers.transport.errors import status_error
from tabetai.providers.transport.reading import LIST_S, REVIEWS_S, reader

WEB_BASE = "https://www.opentable.jp"
GQL_URL = f"{WEB_BASE}/dapi/fe/gql"
ORIGIN_URL = f"{WEB_BASE}/tokyo-restaurants"
_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_MAX_BODY = 8 * 1024 * 1024

# Persisted query hashes. Autocomplete and the restaurant-page queries were observed in DevTools;
# MultiSearchResults is the search-page documentId from the live multi-search JS bundle.
HASH_AUTOCOMPLETE = "fe1d118abd4c227750693027c2414d43014c2493f64f49bcef5a65274ce9c3c3"
HASH_LOCATION_PICKER = "0874f3998d8c3bf2a59575a27850342d1326e071cfd1366957bd1caecb2a2fd8"
HASH_RESTAURANTS_AVAILABILITY = "9d41be178447f0688ceebc509e9e1d8b68c48c02e37a6a5fe313a8231975a4a0"
HASH_REVIEW_SEARCH_RESULTS = "b0b52c8bd66d34c2a5f0a982fc8131a645a45cd2a22576db025f182d4cfaf46a"
HASH_PHOTO_GALLERY = "ad9e5cd72b04161e57c6e084c5981b906c2c1bb3d03a51ed90f280a50bf29d20"
HASH_MULTI_SEARCH_RESULTS = "5ef6fe8bca4fe1aeb0f2c0022fa85c545b931c2ce6bdece6589f9bb26277f2da"
_PHOTO_CATEGORY_BY_ID = {1: "food", 2: "interior", 3: "drink", 4: "menu", 5: "exterior", 6: "other"}

_HOST_SETTINGS = {
    "www.opentable.jp": ("AP", "ja-JP"),
    "opentable.jp": ("AP", "ja-JP"),
    "www.opentable.com": ("NA", "en-US"),
    "opentable.com": ("NA", "en-US"),
    "www.opentable.com.tw": ("AP", "zh-TW"),
    "opentable.com.tw": ("AP", "zh-TW"),
}
_LOCALE_LANG = {
    "tw": "zh-TW",
    "cn": "zh-CN",
    "en": "en-US",
    "ja": "ja-JP",
    "kr": "ko-KR",
    "th": "th-TH",
}

_PRIVILEGED_ACCESS = [
    "UberOneDiningProgram",
    "VisaDiningProgram",
    "VisaEventsProgram",
    "ChaseDiningProgram",
    "VIP",
]
_JSONLD_RE = re.compile(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.I | re.S)
_OT_PHOTO_RE = re.compile(r'https://(?:resizer|images|media)\.otstatic\.com/v\d+/photos/[A-Za-z0-9_/?=&.-]+')
_MENU_LINK_RE = re.compile(r'href=["\'](https?://[^"\']+menu[^"\']*)["\']', re.I)
_WINDOW_VARS_RE = re.compile(
    r'<script[^>]*\bid=["\']primary-window-vars["\'][^>]*>(.*?)</script>',
    re.I | re.S,
)
_FROM_PRICE_LABELS = {"から", "from", "starting at"}
_LUNCH_WORDS = ("lunch", "ランチ", "午餐", "점심")


def _region_and_lang(value: str | None = None, locale: str = "tw") -> tuple[str, str, str]:
    """Return ``(host, database_region, accept_language)`` for a URL and locale."""
    host = _host_for(value, locale)
    region, default_lang = _HOST_SETTINGS.get(host, ("", "en-US"))
    lang = _LOCALE_LANG.get((locale or "").lower(), default_lang)
    return host, region, lang


# The site of each country. Restaurant numbers are the same on all of them.
_SITES = {"JP": "www.opentable.jp", "US": "www.opentable.com"}
_SAME_BLOCK_M = 300
_NEARBY_M = 25_000  # the endpoint also names restaurants of other cities: Lucerne, 40 km away, for Zurich
_PLACEHOLDER_M = 2
# In Japan it fills a short list with places far away: Yokohama for 恵比寿. (a district, a city)
_BESIDE_M = 1_200, 10_000  # next to platforms that do keep to the area
_ALONE_M = 5_000, 15_000  # asked for by name, where so few book that a short ride still helps


def _area_center(area: str | None, market: str = "JP", locate=None) -> dict:
    """The position of an area. An unknown one is an error, never Tokyo. Abroad Google Maps places it."""
    point = area_point(area) if market == "JP" else _place_abroad(area, market, locate)
    if not point:
        raise ValueError(f"OpenTable has no position for {area!r}; ask for a city or station.")
    return {"lat": point["lat"], "lng": point["lng"]}


def _place_abroad(area, market, locate=None) -> dict | None:
    """Google's answer for an area, with its English name."""
    locate = locate or google_places.search
    # The name alone found nothing for Antwerp and Penang, and the middle of the whole district for Porto.
    country = MARKET_DIRECTORY.get(market, ("",))[0]
    asked = [f"{area}, {country}", area] if country and market != "US" and country.casefold() not in (area or "").casefold() else [area]
    return next((found[0] for text in asked if (found := locate(text, lang="en", country=market.lower()))), None) if area else None


def _area_word(area: str | None, market: str) -> str:
    """The area as OpenTable can search it. Abroad it finds nothing for 紐約."""
    if market == "JP" or not area or area.isascii():
        return area or ""
    name = (_place_abroad(area, market) or {}).get("name") or ""
    return name if name.isascii() else area


def _gql_query(operation: str, sha256_hash: str, variables: dict, *, host: str = "www.opentable.jp",
               page_group: str = "seo-landing", page_type: str = "location-landing") -> dict:
    """Execute a persisted GraphQL query inside the shared Chrome BrowserSession."""
    url = f"https://{host}/dapi/fe/gql?optype=query&opname={urllib.parse.quote(operation)}"
    body = json.dumps({
        "operationName": operation,
        "variables": variables,
        "extensions": {"persistedQuery": {"version": 1, "sha256Hash": sha256_hash}},
    })
    headers = {
        "content-type": "application/json",
        "accept": "application/json",
        "x-csrf-token": "",
        "ot-page-group": page_group,
        "ot-page-type": page_type,
        "x-query-timeout": "1500",
    }
    _, text = browser_http.get_session().fetch_text(
        ORIGIN_URL,
        url,
        method="POST",
        headers=headers,
        body=body,
    )
    return json.loads(text)


_default_open = reader("opentable", _MAX_BODY, keep={
    "opname=Autocomplete": LIST_S, "opname=ReviewSearchResults": REVIEWS_S, "opname=photoGallery": REVIEWS_S})


def _gql_http(
    operation: str,
    sha256_hash: str,
    variables: dict,
    *,
    host: str = "www.opentable.jp",
    accept_language: str = "ja-JP",
    page_group: str = "rest-profile",
    page_type: str = "restprofilepage",
    timeout: float = 15.0,
    opener=None,
) -> dict:
    """Execute a public persisted GraphQL query over plain stdlib HTTP (no browser)."""
    url = f"https://{host}/dapi/fe/gql?optype=query&opname={urllib.parse.quote(operation)}"
    body = json.dumps({
        "operationName": operation,
        "variables": variables,
        "extensions": {"persistedQuery": {"version": 1, "sha256Hash": sha256_hash}},
    }).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Accept-Language": accept_language,
            "Origin": f"https://{host}",
            "Referer": f"https://{host}/",
            "x-csrf-token": "",
            "ot-page-group": page_group,
            "ot-page-type": page_type,
            "x-query-timeout": "2000",
            "User-Agent": _USER_AGENT,
        },
        method="POST",
    )
    fetch = opener or _default_open
    try:
        raw = fetch(req, timeout)
    except HTTPError as error:
        retry_after = error.headers.get("Retry-After") if error.headers else None
        raise status_error(url, error.code, f"OpenTable GraphQL HTTP {error.code}", retry_after) from error
    if len(raw) > _MAX_BODY:
        raise ValueError(f"OpenTable response exceeded {_MAX_BODY} bytes")
    return json.loads(raw.decode("utf-8"))


def price_bounds(band: str | None) -> tuple[int | None, int | None]:
    """Lowest and highest per-person amount in an OpenTable price band, when the band names them."""
    text = (band or "").strip()
    nums = [int(part.replace(",", "")) for part in re.findall(r"\d[\d,]*", text)]
    if not nums:
        return None, None
    lowered = text.casefold()
    if len(nums) >= 2:
        if len(nums) != 2 or nums[1] < nums[0] or not nums[1] or re.search(r"\d\.\d", text):
            return None, None
        return nums[0] or None, nums[1]
    amount = nums[0]
    if not amount:
        return None, None
    if any(word in lowered for word in ("under", "below", "up to", "以下", "≤")) or text.startswith(("～", "〜", "~")):
        return None, amount
    if any(word in lowered for word in ("over", "above", "以上", "≥", "から")) or text.endswith(("～", "〜", "~", "+")):
        return amount, None
    return amount, amount


def price_text(band: str | None, symbol: str | None = None) -> str | None:
    """OpenTable's price band per person, short enough for a card: "$31 to $50" -> "$31–50"."""
    low, high = price_bounds(band)
    prefix = re.match(r"^([A-Z]{2,3}[$]?|[^\w\s\d～〜~]+)", (band or "").strip())
    mark = "¥" if band and ("円" in band or "¥" in band) else (
        symbol if symbol and symbol != "?" and symbol != "$" else prefix[1] if prefix else "$"
    )
    if low is not None and high is not None:
        return f"{mark}{low}" if low == high else f"{mark}{low}–{high}"
    if high is not None:
        return f"≤{mark}{high}"
    if low is not None:
        return f"{mark}{low}+"
    return None


def parse_profile_html(html: str) -> dict:
    """Extract metadata, menu link/items, and official photos from OpenTable SSR HTML."""
    result: dict = {"photos": [], "menus": [], "menu_url": None}
    if not isinstance(html, str) or not html:
        return result
    seen_photos: set[str] = set()
    for match in _JSONLD_RE.findall(html):
        try:
            block = json.loads(match.strip())
        except ValueError:
            continue
        items = block if isinstance(block, list) else [block]
        for node in items:
            if not isinstance(node, dict) or node.get("@type") != "Restaurant":
                continue
            if node.get("name") and not result.get("name"):
                result["name"] = node["name"]
            if node.get("servesCuisine") and not result.get("cuisine"):
                result["cuisine"] = node["servesCuisine"]
            if node.get("telephone") and not result.get("phone"):
                result["phone"] = node["telephone"]
            if node.get("priceRange") and not result.get("price_range"):
                result["price_range"] = node["priceRange"]
            agg = node.get("aggregateRating") if isinstance(node.get("aggregateRating"), dict) else {}
            if agg.get("ratingValue") is not None and result.get("rating") is None:
                result["rating"] = agg.get("ratingValue")
            if agg.get("reviewCount") is not None and result.get("review_count") is None:
                result["review_count"] = agg.get("reviewCount")
            menu_field = node.get("hasMenu")
            if isinstance(menu_field, str) and menu_field and not result["menu_url"]:
                result["menu_url"] = menu_field
            elif isinstance(menu_field, dict):
                if isinstance(menu_field.get("url"), str) and not result["menu_url"]:
                    result["menu_url"] = menu_field["url"]
                for sec in menu_field.get("hasMenuSection") or []:
                    if isinstance(sec, dict) and sec.get("name"):
                        result["menus"].append(sec["name"])
            img = node.get("image")
            imgs = img if isinstance(img, list) else ([img] if isinstance(img, str) else [])
            for url in imgs:
                if isinstance(url, str) and url and url not in seen_photos:
                    seen_photos.add(url)
                    result["photos"].append(url)
    for url in _OT_PHOTO_RE.findall(html):
        if url not in seen_photos:
            seen_photos.add(url)
            result["photos"].append(url)
    state = parse_initial_state(html)
    profile = state.get("restaurantProfile") if isinstance(state.get("restaurantProfile"), dict) else {}
    restaurant = profile.get("restaurant") if isinstance(profile.get("restaurant"), dict) else {}
    if restaurant.get("name") and not result.get("name"):
        result["name"] = restaurant["name"]
    if restaurant.get("restaurantId") is not None:
        result["id"] = str(restaurant["restaurantId"])
    address_data = restaurant.get("address")
    if address := _listing_address(address_data, restaurant.get("name")):
        result["address"] = address
    if isinstance(address_data, dict) and result.get("id"):
        result.update(native_locality("opentable", result["id"], "restaurant.address",
                       city=address_data.get("city"), region=address_data.get("state"),
                       country=address_data.get("countryCode") or address_data.get("country")))
    phone = ((restaurant.get("contactInformation") or {}) if isinstance(restaurant.get("contactInformation"), dict) else {})
    if not result.get("phone"):
        result["phone"] = phone.get("formattedPhoneNumber") or phone.get("phoneNumber")
    reviews = ((restaurant.get("statistics") or {}).get("reviews") or {}) if isinstance(restaurant.get("statistics"), dict) else {}
    ratings = reviews.get("ratings") if isinstance(reviews, dict) else None
    raw = ratings.get("overallRatingsDistribution") if isinstance(ratings, dict) else None
    total = ratings.get("count") if isinstance(ratings, dict) else None
    if isinstance(raw, dict):
        raw = {k: v for k, v in raw.items() if k != "__typename"}
    captured = native_histogram(raw, total)
    result[NATIVE_HISTOGRAM] = captured
    if histogram_eligible(captured):
        result.update(review_counts_by_rating=captured["bins"], rating_vote_count=total)
    rating = (ratings.get("overall") or {}) if isinstance(ratings, dict) else {}
    if result.get("rating") is None and rating.get("rating") is not None:
        result["rating"] = rating.get("rating")
    if result.get("review_count") is None and reviews.get("allTimeTextReviewCount") is not None:
        result["review_count"] = reviews.get("allTimeTextReviewCount")
    price_band = restaurant.get("priceBand")
    if isinstance(price_band, dict) and price_band.get("currencySymbol"):
        result["currency_symbol"] = price_band["currencySymbol"]
    if not result.get("price_range") and isinstance(price_band, dict) and price_band.get("name"):
        result["price_range"] = price_band["name"]
    menus = parse_menus(html)
    if menus.get("official_menu_url") and not result["menu_url"]:
        result["menu_url"] = menus["official_menu_url"]
    if not result["menu_url"]:
        m = _MENU_LINK_RE.search(html)
        if m:
            result["menu_url"] = m.group(1)
    return result


def parse_initial_state(html: str) -> dict:
    """Read OpenTable's embedded ``windowVariables.__INITIAL_STATE__`` JSON."""
    if not isinstance(html, str) or not html:
        return {}
    match = _WINDOW_VARS_RE.search(html)
    if not match:
        return {}
    try:
        blob = json.loads(match.group(1))
    except ValueError:
        return {}
    if not isinstance(blob, dict):
        return {}
    variables = blob.get("windowVariables") if isinstance(blob.get("windowVariables"), dict) else blob
    state = variables.get("__INITIAL_STATE__") if isinstance(variables, dict) else None
    return state if isinstance(state, dict) else {}


def _menu_currency(menu: dict) -> str | None:
    currency = menu.get("currency")
    if isinstance(currency, dict):
        code = currency.get("code")
        return code.strip().upper() if isinstance(code, str) and code.strip() else None
    if isinstance(currency, str) and currency.strip():
        return currency.strip().upper()
    return None


def _menu_price_text(price, currency: str | None) -> str | None:
    if price is None:
        return None
    if not isinstance(price, (str, int, float)) or isinstance(price, bool):
        return None
    text = str(price).strip()
    if not text:
        return None
    if currency and not re.search(r"(?i)(?:^|[^a-z])" + re.escape(currency) + r"(?:$|[^a-z])", text):
        # An unlabeled numeric amount uses the explicit currency in the menu book.
        if re.fullmatch(r"\d[\d,.]*(?:\s*[-–]\s*\d[\d,.]*)?", text):
            return f"{text} {currency}"
    return text


def _menu_price_jpy(price, currency: str | None) -> int | None:
    if (currency or "").upper() != "JPY" or price is None:
        return None
    text = str(price).replace(",", "").strip()
    return int(text.split(".")[0]) if re.fullmatch(r"\d+(?:\.0+)?", text) else None


def _menu_variations(item: dict) -> list[dict]:
    rows = []
    for group in item.get("variationGroups") or []:
        if not isinstance(group, dict):
            continue
        for row in group.get("items") or []:
            if isinstance(row, dict):
                rows.append({**row, "variant_group": group.get("title") or group.get("name")})
    return rows


def _menu_item_name(title: str, variation: str | None) -> str:
    label = (variation or "").strip()
    if not label or label.casefold() in _FROM_PRICE_LABELS:
        return title
    return f"{title} / {label}"


def _variant_price(price, currency, label):
    """Separate an explicitly printed minimum from an exact amount."""
    display = _menu_price_text(price, currency)
    fields = {"price": display, "price_text": display, "price_jpy": _menu_price_jpy(price, currency),
              "price_original": str(price) if price not in (None, "") else None}
    if not label or label.casefold() not in _FROM_PRICE_LABELS:
        return fields
    fields["price_jpy"] = None
    fields["price_qualifier_original"] = label
    if display:
        qualified = f"{display} {label}" if label == "から" else f"{label} {display}"
        fields.update(price=qualified, price_text=qualified)
        raw = str(price).strip().replace(",", "")
        if len(raw) <= 18 and re.fullmatch(r"\d+(?:\.\d+)?", raw):
            fields["price_min"] = int(raw.split(".")[0]) if "." not in raw or set(raw.split(".")[1]) == {"0"} else float(raw)
    return fields


def _flatten_menu_item(
    item: dict,
    *,
    book: str | None,
    currency: str | None,
    section: str | None,
    section_note: str | None = None,
) -> tuple[list[dict], list[dict]]:
    title = str(item.get("title") or item.get("name") or "").strip()
    if not title:
        return [], []
    desc = str(item.get("description") or "").strip() or None
    nested = {
        "name": title,
        "description": desc,
        "desc": desc,
        "price": _menu_price_text(item.get("price"), currency),
        "price_jpy": _menu_price_jpy(item.get("price"), currency),
        "variations": [],
    }
    flat = []
    common = {"name_original": title, "currency": currency, "section": section, "menu": book}
    if section_note:
        common["section_note"] = section_note
    note = item.get("notes") or item.get("note")
    if isinstance(note, str) and note.strip():
        common["notes"] = [note.strip()]
    elif isinstance(note, list):
        common["notes"] = [v.strip() for v in note if isinstance(v, str) and v.strip()]
    if common.get("notes"):
        nested["notes"] = common["notes"]
    if item.get("price") not in (None, ""):
        nested["price_original"] = str(item["price"])
        nested["price_text"] = nested["price"]
    variations = _menu_variations(item)
    if item.get("price") not in (None, "") or not variations:
        flat.append({
            "name": title,
            "description": desc,
            "desc": desc,
            "price": nested["price"],
            "price_jpy": nested["price_jpy"],
            "price_original": str(item["price"]) if item.get("price") not in (None, "") else None,
            "price_text": nested["price"],
            **common,
        })
    for variation in variations:
        label = str(variation.get("title") or variation.get("name") or "").strip() or None
        price_fields = _variant_price(variation.get("price"), currency, label)
        nested["variations"].append({
            "name": label,
            **price_fields,
            "group": variation.get("variant_group"),
        })
        flat.append({
            "name": _menu_item_name(title, label),
            "description": desc,
            "desc": desc,
            **price_fields,
            "variant": label,
            "variant_group": variation.get("variant_group"),
            **common,
        })
    return [nested], flat


def _parse_menu_section(
    section: dict,
    *,
    book: str | None,
    currency: str | None,
    path: list[str],
) -> tuple[dict, list[dict]]:
    title = str(section.get("title") or "").strip() or None
    description = str(section.get("description") or "").strip() or None
    here = path + ([title] if title else [])
    section_name = " / ".join(here) if here else None
    items = []
    flat = []
    for item in section.get("items") or []:
        if not isinstance(item, dict):
            continue
        nested, rows = _flatten_menu_item(item, book=book, currency=currency, section=section_name, section_note=description)
        items.extend(nested)
        flat.extend(rows)
    children = []
    for child in section.get("sections") or []:
        if not isinstance(child, dict):
            continue
        parsed, rows = _parse_menu_section(child, book=book, currency=currency, path=here)
        children.append(parsed)
        flat.extend(rows)
    return ({"title": title, "description": description, "items": items, "sections": children}, flat)


def parse_menus(html: str) -> dict:
    """Keep every OpenTable menu book, section, item and priced variation from the restaurant page."""
    state = parse_initial_state(html)
    profile = state.get("restaurantProfile") if isinstance(state.get("restaurantProfile"), dict) else {}
    container = profile.get("menus") if isinstance(profile.get("menus"), dict) else {}
    info = container.get("menuInfo") if isinstance(container.get("menuInfo"), dict) else {}
    restaurant = profile.get("restaurant") if isinstance(profile.get("restaurant"), dict) else {}
    source_id = restaurant.get("restaurantId")
    raw_url = info.get("url")
    menu_url = raw_url.strip() if isinstance(raw_url, str) and raw_url.strip() else None
    books = []
    book_metadata = []
    flat: list[dict] = []
    lunch: list[dict] = []
    for book_order, book in enumerate(container.get("menuData") or [], 1):
        if not isinstance(book, dict):
            continue
        title = str(book.get("title") or "").strip() or None
        currency = _menu_currency(book)
        sections = []
        rows: list[dict] = []
        for section in book.get("sections") or []:
            if not isinstance(section, dict):
                continue
            parsed, items = _parse_menu_section(section, book=title, currency=currency, path=[])
            sections.append(parsed)
            rows.extend(items)
        note = book.get("description")
        updated = book.get("updated") if isinstance(book.get("updated"), str) else None
        description = note.strip() or None if isinstance(note, str) else None
        books.append({"title": title, "description": description, "currency": currency,
                      "updated": updated, "sections": sections})
        book_metadata.append({"scope": "menu_book", "source_provider": "opentable", "book_order": book_order,
                              "title": title, "description": description, "currency": currency, "updated": updated})
        for row in rows:
            row.update(native_menu_title("opentable", source_id, "restaurantProfile.menus.menuData", row.get("name_original")))
            row["menu_book_order"] = book_order
            if updated:
                row["menu_updated"] = updated  # the book's own label, not a verification time
        flat.extend(rows)
        if title and any(word in title.casefold() for word in _LUNCH_WORDS):
            lunch.extend(rows)
    if not flat:
        from tabetai.providers.official_menu import parse_items
        flat = parse_items(html)
    return {
        "menu_url": menu_url,
        "official_menu_url": menu_url,
        "menus": books,
        "menu_book_metadata": book_metadata,
        "menu": flat,
        "lunch_menu": lunch,
        "menu_status": "loaded" if flat else "partial" if menu_url else "unavailable",
        "menu_scope": "provider_menu" if flat else "menu_link" if menu_url else "unavailable",
        "_menus_deferred": False,
    }


def _with_catalog_menu(row, data):
    if not data.get("menu") and data.get("official_menu_url") and not data.get("_menu_failed"):
        from tabetai.providers.official_menu import read_catalog_site
        extra = read_catalog_site({**row, "provider": "opentable"}, data["official_menu_url"])
        return {**data, **extra}
    return data


def _parse_gallery_photo(row: dict) -> dict | None:
    url = row.get("url")
    if not isinstance(url, str) or not url:
        return None
    if url.startswith("//"):
        url = f"https:{url}"
    # A card thumbnail is not adequate for reading menu text. Keep the
    # provider-supplied source separately, and resize only the card image.
    source_url = url
    url = re.sub(r"^https://resizer\.otstatic\.com/v\d+/photos/([\d-]+)$",
                 r"https://resizer.otstatic.com/v4/photos/\1?width=640&height=360", url)
    return {
        "pid": row.get("pid"),
        "url": url,
        "source_url": source_url,
        "category": row.get("category"),
        "source": row.get("source"),
        "width": row.get("width"),
        "height": row.get("height"),
        "title": row.get("title"),
        "timestamp": row.get("timestamp"),
    }


def _parse_review(row: dict) -> dict:
    rating = row.get("rating") if isinstance(row.get("rating"), dict) else {}
    user = row.get("user") if isinstance(row.get("user"), dict) else {}
    photos = []
    for photo in row.get("photos") or []:
        if not isinstance(photo, dict):
            continue
        url = (
            (((photo.get("photoBySize") or {}).get("large") or {}).get("url"))
            or (((photo.get("photoBySize") or {}).get("medium") or {}).get("url"))
            or photo.get("url")
        )
        if isinstance(url, str) and url:
            photos.append(url)
    return {
        "id": row.get("reviewId"),
        "rating": rating.get("overall"),
        "food": rating.get("food"),
        "service": rating.get("service"),
        "ambience": rating.get("ambience"),
        "value": rating.get("value"),
        "text": row.get("text"),
        "language": row.get("language"),
        "translation": row.get("translation"),
        "dined_at": row.get("dinedDateTime"),
        "submitted_at": row.get("submittedDateTime"),
        "author": user.get("nickname"),
        "author_reviews": user.get("numOfApprovedReviews"),
        "photos": photos,
    }


def _parse_autocomplete_restaurants(payload: dict, site: str = "www.opentable.jp") -> list[dict]:
    """Normalize OpenTable `Autocomplete` results into Tabetai venue dicts."""
    items = (((payload or {}).get("data") or {}).get("autocomplete") or {}).get("autocompleteResults") or []
    rows: list[dict] = []
    for item in items:
        if not isinstance(item, dict) or item.get("type") != "Restaurant":
            continue
        rid = str(item.get("id") or "").strip()
        if not rid:
            continue
        url = f"https://{site}/restaurant/profile/{rid}"
        rows.append({
            "provider": "opentable",
            "id": rid,
            "provider_id": f"opentable:{rid}",
            "name": item.get("name"),
            "url": url,
            "booking_url": url,
            "area": item.get("neighborhoodName") or item.get("macroName") or item.get("metroName"),
            "country": item.get("country"),
            "metro_id": item.get("metroId"),
            "geo": {"lat": item["latitude"], "lng": item["longitude"]} if item.get("latitude") and item.get("longitude") else None,
        })
    return rows


def _parse_multi_search_restaurants(payload: dict, site: str = "www.opentable.jp") -> list[dict]:
    """Normalize OpenTable `MultiSearchResults` rows into Tabetai venue dicts."""
    items = (
        ((((payload or {}).get("data") or {}).get("restaurantSearchV2") or {}).get("searchResults") or {}).get("restaurants")
        or []
    )
    rows: list[dict] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        rid = str(item.get("restaurantId") or item.get("id") or "").strip()
        if not rid:
            continue
        coords = item.get("coordinates") if isinstance(item.get("coordinates"), dict) else {}
        lat, lng = coords.get("latitude"), coords.get("longitude")
        reviews = ((item.get("statistics") or {}).get("reviews") or {}) if isinstance(item.get("statistics"), dict) else {}
        rating = (((reviews.get("ratings") or {}).get("overall") or {}) if isinstance(reviews, dict) else {}).get("rating")
        count = reviews.get("allTimeTextReviewCount") if isinstance(reviews, dict) else None
        price_band = item.get("priceBand")
        band_name = price_band.get("name") if isinstance(price_band, dict) else price_band
        band_name = band_name if isinstance(band_name, str) else None
        budget_min, budget_max = price_bounds(band_name)
        neighborhood = item.get("neighborhood") if isinstance(item.get("neighborhood"), dict) else {}
        address_data = item.get("address") if isinstance(item.get("address"), dict) else {}
        cuisine = item.get("primaryCuisine") if isinstance(item.get("primaryCuisine"), dict) else {}
        features = item.get("features") if isinstance(item.get("features"), dict) else {}
        dining = item.get("privateDining") if isinstance(item.get("privateDining"), dict) else {}
        url = f"https://{site}/restaurant/profile/{rid}"
        rows.append({
            "provider": "opentable",
            "id": rid,
            "provider_id": f"opentable:{rid}",
            "name": item.get("name"),
            "url": url,
            "booking_url": url,
            "area": neighborhood.get("name"),
            "address": _listing_address(item.get("address"), item.get("name")),
            **native_locality("opentable", rid, "restaurant.address", city=address_data.get("city"),
                               region=address_data.get("state"), country=address_data.get("countryCode") or address_data.get("country")),
            "cuisine": cuisine.get("name"),
            "dining_style": item.get("diningStyle"),
            "rating": rating if count else None,  # it also gives 5 or 0 to places without a review
            "reviews": count,
            "price_text": price_text(band_name, price_band.get("currencySymbol") if isinstance(price_band, dict) else None),
            "budget_min": budget_min,
            "budget_max": budget_max,
            "photo_urls": _listing_photos(item.get("photos")),
            "private_room": dining.get("hasPrivateDining"),
            "counter": features.get("counter"),
            "bar": features.get("bar"),
            "outdoor": features.get("outdoor"),
            "awards": _listing_awards(item.get("awards")),
            "geo": {"lat": lat, "lng": lng} if lat and lng else None,
        })
    return rows


def _listing_address(address, name=None) -> str | None:
    """The address in one line. Some shops put their own name first, and some cities are also the region."""
    if not isinstance(address, dict):
        return None
    parts = [str(address.get(key) or "").strip() for key in ("line1", "line2", "city", "state", "postCode")]
    if parts[0].casefold() == str(name or "").strip().casefold() and parts[1]:
        parts[0] = ""
    text = ", ".join(dict.fromkeys(part for part in parts if part and not part.isdigit()))
    return text or None


def _thumbnail_width(thumbnail):
    value = str(thumbnail.get("width") or "")
    return int(value) if value.isdecimal() and len(value) <= 5 else 0


def _listing_photos(photos) -> list[str]:
    gallery = ((photos or {}).get("gallery") or {}) if isinstance(photos, dict) else {}
    urls: list[str] = []
    for shot in gallery.get("photos") or []:
        thumbs = shot.get("thumbnails") if isinstance(shot, dict) else None
        choices = [t for t in thumbs or [] if isinstance(t, dict) and str(t.get("url")).startswith("https://")]
        url = max(choices, key=_thumbnail_width, default={}).get("url")
        if isinstance(url, str) and url.startswith("https://") and url not in urls:
            urls.append(url)
    return urls


def _listing_awards(awards) -> list[dict]:
    found = []
    for award in awards or []:
        if isinstance(award, dict) and award.get("name"):
            found.append({"name": award["name"], "year": award.get("year")})
    return found


def _nearby(rows: list[dict], center: dict, area: str | None, market: str, *, native_only=False) -> list[dict]:
    """Rows abroad near the asked area. One without a position of its own gets the middle of a city, so its address decides."""
    near = [(row, distance_m(center, row["geo"])) for row in rows if row["geo"]]
    asked = (area if native_only else _area_word(area, market)).casefold() if area and any(apart <= _PLACEHOLDER_M for _, apart in near) else ""

    def there(row):
        address = (row.get("address") or "").casefold()
        return asked in address or address.rsplit(",", 1)[-1].strip() in asked

    return [row for row, apart in near if apart <= _NEARBY_M and (apart > _PLACEHOLDER_M or there(row))]


def _within(rows: list[dict], query: SearchQuery, reach: tuple[int, int], *, center=None) -> list[dict]:
    center, district = center or _area_center(query.area), (area_path(query.area) or "").count("/") >= 2
    far = reach[0 if district or exact_point(query.area) else 1]
    return [row for row in rows if row["geo"] and distance_m(center, row["geo"]) <= far]


def _area_genre(row, query):
    """District, then cuisine. A district with its own " / " (North Panhandle / USF) would read as a cuisine."""
    return " / ".join(filter(None, (re.sub(r"\s*/\s*", "/", row.get("area") or query.area or ""), row.get("cuisine"))))


_JAPANESE_COURSES = {"kaiseki", "kappo", "kyoto_cuisine", "obanzai"}  # filed under 日本料理 there


def _food_word(query: SearchQuery) -> str:
    """The asked cuisine in the words of the country's site: hot_pot -> "hot pot", sushi -> "寿司" in Japan."""
    kind = query.genre or ""
    return search_word(kind, query.market).replace("_", " ")


def _search_sort(sort: str | None) -> str:
    key = (sort or "").strip().lower()
    if key in ("rating", "highest_rated", "score"):
        return "RATING"
    if key in ("distance", "nearest"):
        return "DISTANCE"
    return "WEB_CONVERSION"


def _price_ids(market: str, budget_min: int | None, budget_max: int | None) -> list[int] | None:
    """OpenTable price-band ids that can still fit the asked budget."""
    if market not in ("JP", "US") or (budget_min is None and budget_max is None):
        return None
    bands = ((2, None, 5000), (3, 5001, 10000), (4, 10001, None)) if market == "JP" else (
        (2, None, 30), (3, 31, 50), (4, 51, None)
    )
    chosen = []
    for band_id, low, high in bands:
        if budget_min is not None and high is not None and high < budget_min:
            continue
        if budget_max is not None and low is not None and low > budget_max:
            continue
        chosen.append(band_id)
    return chosen or None


def _price_sort_key(row: dict) -> tuple:
    amount = row.get("budget_min")
    if amount is None:
        amount = row.get("budget_max")
    return (amount is None, amount or 0)


def _listing_payload(payload: dict | None) -> bool:
    data = (payload or {}).get("data") if isinstance(payload, dict) else None
    return isinstance(data, dict) and isinstance(data.get("restaurantSearchV2"), dict)


def _within_budget(row: dict, budget_min: int | None, budget_max: int | None, market=None) -> bool:
    market = market or row.get("market")
    if market:
        return normalize_price(row, market, provider="opentable").overlaps(budget_min, budget_max)
    return overlaps(row.get("budget_min"), row.get("budget_max"), budget_min, budget_max)


def _offset_time(base_time: str | None, offset_minutes: int) -> str | None:
    if not isinstance(base_time, str) or ":" not in base_time:
        return None
    try:
        hh, mm = [int(x) for x in base_time.strip()[:5].split(":", 1)]
        total = hh * 60 + mm + int(offset_minutes)
        return f"{total // 60:02d}:{total % 60:02d}" if 0 <= total < 24 * 60 else None  # else it is another day
    except ValueError:
        return None


def _parse_availability_slots(payload: dict, rid: str, *, base_time: str | None = None) -> list[dict]:
    """Extract available time slots for one restaurant from `RestaurantsAvailability`."""
    data = (payload or {}).get("data") or {}
    restaurants = data.get("availability") or data.get("restaurants") or []
    if isinstance(restaurants, dict):
        restaurants = [restaurants]
    slots: list[dict] = []
    for row in restaurants:
        if not isinstance(row, dict):
            continue
        row_id = str(row.get("restaurantId") or row.get("rid") or "")
        if row_id and row_id != str(rid):
            continue
        for day in row.get("availabilityDays") or []:
            for slot in (day.get("slots") if isinstance(day, dict) else []) or []:
                if not isinstance(slot, dict):
                    continue
                if slot.get("isAvailable") is False:
                    continue
                dt = slot.get("dateTime") or slot.get("time")
                if dt:
                    time_label = str(dt).partition("T")[2][:5] or str(dt)
                elif isinstance(slot.get("timeOffsetMinutes"), (int, float)):
                    time_label = _offset_time(base_time, int(slot["timeOffsetMinutes"]))
                else:
                    time_label = None
                if time_label:
                    slots.append({
                        "time": time_label,
                        "type": slot.get("type"),
                        "points": slot.get("points") if slot.get("points") is not None else slot.get("pointsValue"),
                    })
    return slots


# Why an hour has no time, in OpenTable's words. Any other word leaves the seats unknown.
_EMPTY_HOUR = {"NoTimesExist", "NotFarEnoughInAdvance"}
_NO_TIMES = {"TooFarInAdvance": "not_open_yet", "BelowMinPartySize": "party_too_small",
             "BlockedDay": "no_booking_day", "NotBookable": "no_online_booking"}


def _no_times_reasons(payload: dict, rid: str) -> set[str]:
    rows = (payload.get("data") or {}).get("availability") or []
    if rows == [None]:
        return {"NotBookable"}  # the site only lists this place
    return {reason for row in rows if isinstance(row, dict) and str(row.get("restaurantId")) == str(rid)
            for day in row.get("availabilityDays") or [] for reason in day.get("noTimesReasons") or []}


def _other_hours(clock: str) -> list[str]:
    """The hours that, with the asked one, cover the whole day: each answer reaches three hours to both sides."""
    asked = int(clock[:2]) * 60 + int(clock[3:5])
    marks = {*range(asked % 360, asked, 360), *range(asked + 360, 24 * 60, 360)}
    if max({asked, *marks}) + 180 < 24 * 60 - 1:
        marks.add(24 * 60 - 1)
    return [f"{mark // 60:02d}:{mark % 60:02d}" for mark in sorted(marks)]


def _availability_variables(restaurant_ids: list[int], date: str, time: str, people: int,
                            database_region: str = "AP", more_days: int = 0) -> dict:
    return {
        "onlyPop": False,
        "forwardDays": more_days,
        "requireTimes": False,
        "requireTypes": [],
        "privilegedAccess": list(_PRIVILEGED_ACCESS),
        "includeGuestTagAccessRules": False,
        "includeAvailableSpaces": False,
        "includeMetaSearchListingSlots": False,
        "includeSlotTypes": False,
        "restaurantIds": restaurant_ids,
        "date": date,
        "time": time,
        "partySize": int(people),
        "databaseRegion": database_region,
    }


class OpenTableCatalog(VenueCatalog):
    """Read-only OpenTable catalog implementing Tabetai's VenueCatalog contract."""

    lists_times = False  # cross-provider slot checks require a supported channel

    def __init__(self, *, opener=None, places=None, review_aspect_rights=None):
        self._opener, self._google = opener, places
        self._review_aspect_rights = review_aspect_rights
        self._directory_centers = {}

    def restaurant_id(self, url: str) -> str | None:
        return restaurant_id(url)

    def booking_link(self, url: str, locale: str = "tw") -> str | None:
        return booking_link(url, locale)

    def search(self, query: SearchQuery) -> list[dict]:
        if query.market != "JP" and not query.keyword and self._google is not None:
            return self._rated(query)
        center = _area_center(query.area, query.market)
        self._directory_centers[(query.area, query.market)] = center
        rows = None if self._google is not None else self._listings(query, center)
        if rows is None:
            rows = self._named(query.keyword or _area_word(query.area, query.market), center, query.market, query.area)
        if query.min_rating:
            rows = [row for row in rows if row.get("rating") is not None and row["rating"] >= query.min_rating]
        budget_max = query.budget_max if query.budget_max is not None else query.max_lunch_budget
        if query.budget_min is not None or budget_max is not None:
            rows = [row for row in rows if _within_budget(row, query.budget_min, budget_max, query.market)]
        if query.private_room:
            rows = [row for row in rows if row.get("private_room")]
        if query.counter:
            rows = [row for row in rows if row.get("counter")]
        sort_key = (query.sort or "").strip().lower()
        if sort_key in ("distance", "nearest"):
            rows.sort(key=lambda r: (r.get("geo") is None, distance_m(center, r["geo"]) if r.get("geo") else 0))
        elif sort_key in ("name", "alpha"):
            rows.sort(key=lambda r: (r.get("name") or "").casefold())
        elif sort_key in ("rating", "highest_rated", "score"):
            rows.sort(key=lambda r: (r.get("rating") is not None, r.get("rating") or 0, r.get("reviews") or 0), reverse=True)
        elif sort_key in ("reviews", "review_count", "popular"):
            rows.sort(key=lambda r: (r.get("reviews") or 0, r.get("rating") or 0), reverse=True)
        elif sort_key in ("price", "price_asc", "low_price"):
            rows.sort(key=_price_sort_key)
        return rows[: query.limit] if query.limit else rows

    def enrich_for_ranking(self, venue: dict, locale: str = "tw") -> dict:
        """What the restaurant's own page says, with its rating here, its photos and what its guests wrote."""
        with ThreadPoolExecutor(max_workers=1) as pool:
            shown = pool.submit(self.own_photos, venue, locale)
            return {**self._page_and_reviews(venue, locale), "hero_photo_urls": shown.result()}

    def _page_and_reviews(self, venue: dict, locale: str) -> dict:
        with ThreadPoolExecutor(max_workers=1) as pool:
            written = pool.submit(optional, lambda: self.reviews(venue["url"], page_size=10, locale=locale), {})
            page = self._own_page(venue, locale)
            info = {**page, "name": venue["name"], "telephone": page.get("telephone") or venue.get("telephone")}
            texts = (written.result()[0] or {}).get("reviews") or []
        # Reuse the same page of reviews; the source is language-prioritized.
        rid = restaurant_id(venue.get("url") or "")
        branch = branch_key(venue)
        verified = bool(rid and branch == "opentable:" + rid and page.get("_source_profile_verified") is True)
        if capture := sample_capture("opentable", texts, basis="language_prioritized", branch_verified=verified):
            info["_review_capture"] = [capture]
        if verified:
            if topics := venue_topics("opentable", venue, info, texts):
                info["review_topics"] = [topics]
            aspects = native_aspects("opentable", branch, texts, rights=self._review_aspect_rights)
            if aspects:
                info["review_aspects"] = aspects
        # Language prioritisation makes this an incomplete time series.
        if audit := audit_reviews(texts):
            info["review_integrity"] = {"opentable": audit}
        info["reviews_recent"] = [{"rating": item["rating"], "excerpt": item["text"][:400], "date": (item.get("dined_at") or "")[:10]}
                                  for item in texts if item.get("text")][:5]
        return info

    def enrich_shortlist(self, venue: dict, locale: str = "tw", **_) -> dict:
        """Without the photos: they choose no restaurant, and each request here delays the next page by half a second."""
        return {**self._page_and_reviews(venue, locale), "_photos_deferred": True}

    def own_photos(self, venue: dict, locale: str = "tw") -> list[str]:
        return self._with_photos(venue, locale)["photo_urls"]

    def menus(self, venue: dict, locale: str = "tw", info: dict | None = None) -> dict:
        if isinstance(info, dict) and info.get("menu_status") in {"loaded", "partial", "unavailable"} and "menu" in info:
            data = {key: info[key] for key in (
                "menu_url", "official_menu_url", "menus", "menu_book_metadata", "menu", "lunch_menu",
                "menu_status", "menu_scope", "menu_source", "_menus_deferred",
            ) if key in info}
            return _with_catalog_menu({**info, **venue}, data)
        url = venue.get("url") or venue.get("booking_url") or ""
        target = booking_link(url, locale) if url else ""
        if not target:
            return {"menu": [], "menus": [], "lunch_menu": [], "menu_status": "unavailable", "_menu_failed": True}
        page, ok = optional(lambda: browser_http.get_session().fetch_text(target, target), None)
        if not ok or not isinstance(page, tuple) or len(page) != 2:
            return {"menu": [], "menus": [], "lunch_menu": [], "menu_status": "unavailable", "_menu_failed": True}
        return _with_catalog_menu(venue, parse_menus(page[1]))

    def context_directory_page(self, query):
        """Only the native directory, using the exact primary search location.

        Unlike search(), this cannot start Places discovery, geocode again
        or substitute an autocomplete list when the directory did not answer.
        """
        center = self._directory_centers.get((query.area, query.market))
        if not center:
            raise ValueError("Primary search location unavailable")
        rows = self._listings(query, center, native_only=True)
        if rows is None:
            raise ValueError("OpenTable directory unavailable")
        return rows

    def context_lead_detail(self, row, locale):
        return self._own_page(row, locale, native_only=True)

    def _listings(self, query: SearchQuery, center: dict, *, native_only=False) -> list[dict] | None:
        """Keyword search with rating and price. None means the listing query did not answer."""
        site = _SITES.get(query.market, _SITES["US"])
        term = (query.keyword or (query.dish[0] if query.dish else None) or _food_word(query) or (query.area if native_only else _area_word(query.area, query.market)) or "").strip()
        country = query.market
        tld = site.removeprefix("www.opentable.")
        limit = query.limit or 20
        budget_max = query.budget_max if query.budget_max is not None else query.max_lunch_budget
        wide = bool(
            query.min_rating or query.budget_min is not None or budget_max is not None
            or query.private_room or query.counter
            or (query.sort or "").strip().lower() in (
                "rating", "highest_rated", "score", "reviews", "review_count", "popular",
                "price", "price_asc", "low_price",
            )
        )
        page_size = min(50, max(limit, 20) if wide else max(limit, 1))
        pages = max(1, int(query.pages or 1))
        start_page = max(1, int(query.start_page or 1))
        prices = _price_ids(query.market, query.budget_min, budget_max)
        rows: list[dict] = []
        seen: set[str] = set()
        answered = False
        for page in range(start_page, start_page + pages):
            variables = {
                "originalTerm": term,
                "intentModifiedTerm": term,
                "latitude": center["lat"],
                "longitude": center["lng"],
                "countryCode": country,
                "tld": tld,
                "withFacets": False,
                "shouldIncludeDeliveryDetails": False,
                "shouldIncludeTakeoutDetails": False,
                "withPointRedemptionRewards": False,
                "maxSearchResults": page_size,
                "skipSearchResults": (page - 1) * page_size,
                "sortBy": _search_sort(query.sort),
                "partySize": int(query.people or 2),
            }
            if prices:
                variables["prices"] = prices
            if query.counter:
                variables["tableCategories"] = ["counter"]
            if query.vacancy_date:
                variables["date"] = query.vacancy_date
            if query.vacancy_time:
                variables["time"] = query.vacancy_time
            payload = self._listing_payload(variables, site)
            if payload is None:
                return rows if answered else None
            answered = True
            batch = _parse_multi_search_restaurants(payload, site)
            if not batch and payload.get("errors"):
                return rows if rows else None
            added = 0
            for row in batch:
                if row["id"] in seen:
                    continue
                seen.add(row["id"])
                rows.append(row)
                added += 1
            if added == 0:
                break
        if query.market != "JP":
            rows = (_nearby(rows, center, query.area, query.market, native_only=True) if native_only
                    else _nearby(rows, center, query.area, query.market))
        elif not query.keyword:
            rows = (_within(rows, query, _ALONE_M, center=center) if native_only
                    else _within(rows, query, _ALONE_M))
        for row in rows:
            row["area_genre"] = _area_genre(row, query)
        if query.genre and not query.keyword:
            # The list also names a French restaurant for "sushi", so the cuisine label has to say it.
            asked, kind = _food_word(query).casefold(), cuisine_id(query.genre)
            named = [row for row in rows if asked in (label := (row["cuisine"] or "").casefold())
                     or kind in CUISINES and cuisine_id(label) == kind]
            for row in named:
                row["word_listed"] = True
            if query.market == "JP" and kind in CUISINES:  # the US site files a sushi bar under "Japanese", this one does not
                rows = named = named or [row for row in rows if kind in _JAPANESE_COURSES and cuisine_id(row["cuisine"]) == "washoku"]
            for row in named or rows:  # no label says "brunch", and then the list is all there is
                row["genre_listed"] = True
        return rows

    def _listing_payload(self, variables: dict, site: str) -> dict | None:
        payload, ok = optional(
            lambda: _gql_http(
                "MultiSearchResults",
                HASH_MULTI_SEARCH_RESULTS,
                variables,
                host=site,
                accept_language=_HOST_SETTINGS.get(site, ("AP", "ja-JP"))[1],
                page_group="multi-search",
                page_type="multi-search",
                opener=self._opener,
            ),
            None,
        )
        if not ok or not _listing_payload(payload):
            payload, ok = optional(
                lambda: _gql_query(
                    "MultiSearchResults",
                    HASH_MULTI_SEARCH_RESULTS,
                    variables,
                    host=site,
                    page_group="multi-search",
                    page_type="multi-search",
                ),
                None,
            )
        return payload if ok and _listing_payload(payload) else None

    def listing(self, query: SearchQuery) -> list[dict]:
        """Use first-party results. An injected Maps reader can separately resolve booking links."""
        if self._google is None:
            center = _area_center(query.area, query.market)
            self._directory_centers[(query.area, query.market)] = center
            rows = self._listings(query, center)
            if rows is None:
                raise OSError("OpenTable listing unavailable")
            if query.market == "JP":
                # Without a review it says nothing that the other platforms lack, and would take a rated place's turn.
                rows = [row for row in _within(rows, query, _BESIDE_M) if row["reviews"]]
            return [dict(r, neighborhood=r.get("area"), price_band=r.get("price_text"),
                         area_genre=r.get("area_genre") or _area_genre(r, query))
                    for r in rows[:query.limit]]
        wide = replace(query, limit=20, min_rating=None, sort=None)
        with ThreadPoolExecutor(max_workers=2) as pool:
            found = [row for rows in pool.map(lambda more: self._places().search(wide, more), ("opentable", "reservations"))
                     for row in rows]
        rows = {}
        for place in found:
            rid = restaurant_id(place.get("opentable_url")) or ""
            if not _RID_RE.match(rid):  # only numeric restaurant IDs are fetched directly
                continue
            url = f"https://{_SITES.get(query.market, _SITES['US'])}/restaurant/profile/{rid}"
            kept = ("name", "address", "telephone", "geo", "cuisine", "area_genre", "official_url", "time_zone",
                    "genre_listed", "word_listed")
            rows.setdefault(rid, {**{key: place[key] for key in kept if key in place}, "provider": "opentable", "id": rid,
                                  "provider_id": f"opentable:{rid}", "url": url, "booking_url": url,
                                  "rating": None, "reviews": None})
        return list(rows.values())

    def _places(self):
        if self._google is None:
            from tabetai.providers.adapters.google_maps import create_catalog

            self._google = create_catalog()
        return self._google

    def _rated(self, query: SearchQuery) -> list[dict]:
        """The list with each restaurant's own rating. A page that fails leaves its place unrated."""
        with ThreadPoolExecutor(max_workers=4) as pool:
            rows = list(pool.map(lambda row: optional(lambda: self._own_page(row, query.locale), row)[0],
                                 self.listing(query)[:query.limit or 10]))
        rows = [row for row in rows if not (query.min_rating and row["rating"] and row["rating"] < query.min_rating)]
        return sorted(rows, key=lambda row: (-(row["rating"] or 0), -(row["reviews"] or 0)))

    def _named(self, term: str, center: dict, market: str, area: str | None = None) -> list[dict]:
        """Restaurants that OpenTable suggests for a word near a position."""
        site = _SITES.get(market, _SITES["US"])
        variables = {"term": term.strip(), "latitude": center["lat"], "longitude": center["lng"], "useNewVersion": True}
        payload, ok = optional(
            lambda: _gql_http(
                "Autocomplete",
                HASH_AUTOCOMPLETE,
                variables,
                host=site,
                accept_language=_HOST_SETTINGS.get(site, ("AP", "ja-JP"))[1],
                page_group="seo-landing",
                page_type="location-landing",
                opener=self._opener,
            ),
            None,
        )
        if not ok or not isinstance(payload, dict):
            payload = _gql_query("Autocomplete", HASH_AUTOCOMPLETE, variables, host=site)
        rows = _parse_autocomplete_restaurants(payload, site)
        if market != "JP":
            rows = _nearby(rows, center, area, market)
        return rows

    def counterpart(self, place: dict, market: str, locale: str = "tw") -> dict | None:
        """OpenTable's own page of a known restaurant, with its rating, price, menu link and photos."""
        link = place.get("opentable_url")
        if _RID_RE.match(restaurant_id(link) or ""):  # non-numeric URLs fall back to name search
            found, _ = optional(lambda: self._own_page({"provider": "opentable", "name": place["name"], "url": link}, locale), None)
            if found and linked_listing(place, found):
                return self._with_photos(found, locale)
        for row in self._named(place["name"], place["geo"], market) if place.get("geo") else ():
            apart = distance_m(place["geo"], row["geo"])
            # A name written otherwise ("STK - Chicago") is worth a look only on the same spot.
            if apart > _SAME_BLOCK_M or apart > SAME_SPOT_M and not related_names(place, row):
                continue
            row = self._own_page(row, locale)
            if same_listing(place, row):
                return self._with_photos(row, locale)
        return None

    @staticmethod
    def _own_page(row: dict, locale: str, *, native_only=False) -> dict:
        _, page = browser_http.get_session().fetch_text(row["url"], row["url"])
        facts = parse_profile_html(page)
        ident = str(row.get("id") or restaurant_id(row["url"]) or "")
        source_row = dict(row)
        if facts.get("id") == ident:
            source_row.update(id=ident, name=facts.get("name") or row["name"], address=facts.get("address") or row.get("address"))
            # Keep the independently observed detail locality, not only the
            # search listing's city. The original row retains its own marker
            # so a same-id but contradictory structured address fails closed.
            if facts.get("_branch_locality"):
                source_row["_branch_locality"] = facts["_branch_locality"]
        elif facts.get("id") is not None:
            # A known different profile cannot supply this branch's context.
            source_row["_identity_conflict"] = True
        menus = parse_menus(page)
        if not native_only and facts.get("id") in (None, ident):
            menus = _with_catalog_menu(source_row, menus)
        return {**source_row, "_source_profile_verified": facts.get("id") == ident,
                "name": facts.get("name") or row["name"], "telephone": facts.get("phone"),
                **({k: facts[k] for k in ("review_counts_by_rating", "rating_vote_count", NATIVE_HISTOGRAM) if k in facts}
                   if ident and facts.get("id") == ident == str(restaurant_id(row["url"]) or "")
                   and row.get("provider_id") in (None, "opentable:" + ident) else
                   {NATIVE_HISTOGRAM: native_histogram(None, None, state="unverified_branch")}),
                "rating": facts.get("rating"), "reviews": facts.get("review_count"),
                "price_text": price_text(facts.get("price_range"), facts.get("currency_symbol")),
                "official_menu_url": menus.get("official_menu_url") or facts.get("menu_url"),
                **menus}

    def _with_photos(self, row: dict, locale: str) -> dict:
        """Only what the restaurant uploaded, dishes first. Its album also holds the photos of diners."""
        album, _ = optional(lambda: self.photo_gallery(row["url"], page_size=30, locale=locale), {})
        own = [shot for shot in album.get("photos") or [] if shot.get("source") == "Restaurant"]
        own.sort(key=lambda shot: shot.get("category") != "food")
        return {**row, "photo_urls": [shot["url"] for shot in own[:5]]}

    def seats(self, page: dict, day: str, people: int, clock: str) -> list[str]:
        """Start times on sale near the hour for a page from `counterpart`."""
        return sorted({slot["time"] for slot in self.availability_slots(page["url"], day, people, time=clock)})

    def reviews(self, url: str, *, page: int = 1, page_size: int = 10, sort_by: str = "newestReview",
                locale: str = "tw") -> dict:
        """Fetch paginated reviews (with translations and photos) over plain HTTP."""
        rid = restaurant_id(url)
        if not rid or not _RID_RE.match(rid):
            return {"reviews": [], "total_count": 0, "total_pages": 0, "page": page}
        host, _, lang = _region_and_lang(url, locale)
        payload = _gql_http(
            "ReviewSearchResults",
            HASH_REVIEW_SEARCH_RESULTS,
            {
                "prioritiseUserLanguage": True,
                "gpid": 0,
                "restaurantId": int(rid),
                "page": int(page),
                "pageSize": int(page_size),
                "sortBy": sort_by,
                "searchTerm": "",
                "highlightFormat": "index",
            },
            host=host,
            accept_language=lang,
            opener=self._opener,
        )
        res = (((payload or {}).get("data") or {}).get("restaurant") or {}).get("reviewSearchResults") or {}
        rows = [_parse_review(r) for r in (res.get("reviews") or []) if isinstance(r, dict)]
        return {
            "reviews": rows,
            "total_count": res.get("totalCount") or 0,
            "total_pages": res.get("totalPages") or 0,
            "page": res.get("page") or page,
        }

    def detail(self, url: str, locale: str = "tw", *, include_reviews: bool = True) -> dict:
        rid = restaurant_id(url)
        if not rid:
            raise ValueError(f"Unsupported OpenTable URL: {url}")
        target = booking_link(url, locale)
        info = {
            "provider": "opentable",
            "id": rid,
            "provider_id": f"opentable:{rid}",
            "name": None,
            "url": target,
            "booking_url": target,
            "form_url": target,
        }
        if _RID_RE.match(rid):
            if include_reviews:
                review_data, ok = optional(lambda: self.reviews(target, page=1, page_size=10, locale=locale), None)
                if ok and isinstance(review_data, dict):
                    info["reviews"] = review_data["reviews"]
                    info["review_count"] = review_data["total_count"]
            page, page_ok = optional(lambda: browser_http.get_session().fetch_text(target, target), None)
            if page_ok and isinstance(page, tuple) and len(page) == 2:
                facts = parse_profile_html(page[1])
                info.update({
                    "name": facts.get("name") or info.get("name"),
                    "telephone": facts.get("phone"),
                    **({k: facts[k] for k in ("review_counts_by_rating", "rating_vote_count", NATIVE_HISTOGRAM) if k in facts}
                       if facts.get("id") == rid else
                       {NATIVE_HISTOGRAM: native_histogram(None, None, state="unverified_branch")}),
                    "rating": facts.get("rating"),
                    "price_text": price_text(facts.get("price_range"), facts.get("currency_symbol")),
                })
                if info.get("review_count") is None and facts.get("review_count") is not None:
                    info["review_count"] = facts.get("review_count")
                info.update(parse_menus(page[1]))
                if facts.get("id") == rid:
                    aspects = native_aspects("opentable", "opentable:" + rid, info.get("reviews"),
                                             rights=self._review_aspect_rights)
                    if aspects:
                        info["review_aspects"] = aspects
                if facts.get("id") == rid and facts.get("_branch_locality"):
                    info["_branch_locality"] = facts["_branch_locality"]
                if facts.get("id") == rid and facts.get("address"):
                    info["address"] = facts["address"]
                    info.update(_with_catalog_menu(info, info))
                if not info.get("official_menu_url"):
                    info["official_menu_url"] = facts.get("menu_url")
                    info["menu_url"] = info.get("menu_url") or facts.get("menu_url")
            else:
                info.update({
                    "menu": [], "menus": [], "lunch_menu": [],
                    "menu_status": "unavailable", "_menu_failed": True,
                })
        return info

    def menu_detail(self, url: str, locale: str = "tw") -> dict:
        return self.detail(url, locale, include_reviews=False)

    def enrich(
        self,
        venue: dict,
        locale: str = "tw",
        *,
        include_gallery: bool = True,
        meal: str | None = None,
        menu_mode: str = "always",
    ) -> dict:
        return {**self.detail(venue.get("url") or venue.get("booking_url") or "", locale), **venue}

    def photo_gallery(
        self,
        url: str,
        *,
        categories: list[str] | tuple[str, ...] | None = None,
        page: int = 1,
        page_size: int = 15,
        locale: str = "tw",
        include_google_photos: bool = True,
    ) -> dict:
        """Fetch categorized restaurant photos (food, drink, interior, menu, etc.) over pure HTTP."""
        rid = restaurant_id(url)
        if not rid or not _RID_RE.match(rid):
            return {"photos": [], "total_count": 0, "page": page}
        host, _, lang = _region_and_lang(url, locale)
        cats = [str(c).lower() for c in (categories or ()) if c]
        payload = _gql_http(
            "photoGallery",
            HASH_PHOTO_GALLERY,
            {
                "restaurantId": int(rid),
                "pageSize": int(page_size),
                "pageNumber": int(page),
                "instagramOptOut": True,
                "includeGooglePhotos": bool(include_google_photos),
                "categories": cats,
            },
            host=host,
            accept_language=lang,
            opener=self._opener,
        )
        gallery_v3 = ((((payload or {}).get("data") or {}).get("restaurant") or {}).get("photos") or {}).get("galleryV3") or {}
        items = []
        for row in gallery_v3.get("photos") or []:
            if isinstance(row, dict):
                parsed = _parse_gallery_photo(row)
                if parsed:
                    items.append(parsed)
        return {
            "photos": items,
            "total_count": gallery_v3.get("totalCount") or len(items),
            "page": page,
        }

    def selected_menu(self, venue: dict, locale: str = "tw", info: dict | None = None) -> dict:
        """Collect explicit restaurant-owned menu photos for one selected branch."""
        data = self.menus(venue, locale, info)
        target = venue.get("url") or (info or {}).get("url")
        if not target or not restaurant_id(target):
            return data
        photos, seen = [], set()
        total, observed = 0, 0
        failed = False
        for page in range(1, 4):
            gallery, ok = optional(lambda: self.photo_gallery(target, categories=["menu"], page=page,
                                                               page_size=15, locale=locale, include_google_photos=False), {})
            if not ok:
                failed = True
                break
            rows = gallery.get("photos") or []
            if not rows:
                break
            total = max(total, gallery.get("total_count") or 0)
            new = 0
            for row in rows:
                key = row.get("pid") or row.get("source_url")
                if not key or key in seen:
                    continue
                seen.add(key)
                new += 1
                url = row.get("source_url")
                if (row.get("category") == "menu" and row.get("source") == "Restaurant"
                        and isinstance(url, str) and re.match(r"https://(?:resizer|images|media)\.otstatic\.com/", url)
                        and url not in photos):
                    photos.append(url)
            observed += len(rows)
            if not new or observed >= total:
                break
        data["menu_photos"] = photos
        data["menu_photo_total"] = total
        data["menu_assets_partial"] = failed or observed < total
        if failed or observed < total or photos and not data.get("menu"):
            data["menu_status"] = "partial" if data.get("menu") or photos or data.get("official_menu_url") else "unavailable"
        if not data.get("menu") and photos:
            data["menu_scope"] = "menu_photos"
        return data

    def gallery(self, venue: dict, locale: str = "tw", *, categories=(1, 3, 4), include_page: bool = True) -> dict:
        raw_url = venue.get("url") or venue.get("booking_url") or ""
        target = booking_link(raw_url, locale)
        photos: list[str] = []
        items: list[dict] = []
        menu_url = None
        rid = restaurant_id(raw_url)
        if rid and _RID_RE.match(rid):
            cat_names = [
                c.lower() if isinstance(c, str) else _PHOTO_CATEGORY_BY_ID.get(c, "")
                for c in (categories or ())
            ]
            cat_names = [c for c in cat_names if c]
            gal_data, ok = optional(
                lambda: self.photo_gallery(target, categories=cat_names, page=1, page_size=15, locale=locale),
                None,
            )
            if ok and isinstance(gal_data, dict):
                for item in gal_data.get("photos") or []:
                    items.append(item)
                    if item["url"] not in photos:
                        photos.append(item["url"])
            if not photos:
                review_data, ok = optional(lambda: self.reviews(target, page=1, page_size=10, locale=locale), None)
                if ok and isinstance(review_data, dict):
                    for rev in review_data["reviews"]:
                        for photo_url in rev.get("photos") or []:
                            if photo_url not in photos:
                                photos.append(photo_url)
        if include_page and target and not photos:
            html_pair, ok = optional(lambda: browser_http.get_session().fetch_text(target, target), None)
            if ok and isinstance(html_pair, tuple) and len(html_pair) == 2:
                parsed = parse_profile_html(html_pair[1])
                menu_url = parsed.get("menu_url")
                for photo_url in parsed.get("photos") or []:
                    if photo_url not in photos:
                        photos.append(photo_url)
        out = {"provider": "opentable", "url": target, "photos": photos, "count": len(photos)}
        if items:
            out["items"] = items
        if menu_url:
            out["menu_url"] = menu_url
        return out

    times_near_hour = True  # one answer covers three hours on each side of the asked time

    def _availability(self, url: str, rid: str, date: str, time: str, people: int, locale: str,
                      more_days: int = 0) -> dict | None:
        """One answer about one hour, or None when it could not be read. `more_days` asks for that hour on the days after too."""
        host, region, lang = _region_and_lang(url, locale)
        # Every region answered the same for restaurants in eight countries (2026-12-30).
        vars_ = _availability_variables([int(rid)], date, time, people, database_region=region or "NA", more_days=more_days)
        # www.opentable.com.tw serves RestaurantsAvailability over plain HTTP for both NA and AP
        # regions (verified 2026-12-28). Fall back to BrowserSession on the source host if unavailable.
        for read in (
            lambda: _gql_http("RestaurantsAvailability", HASH_RESTAURANTS_AVAILABILITY, vars_,
                              host="www.opentable.com.tw", accept_language=lang, opener=self._opener),
            lambda: _gql_query("RestaurantsAvailability", HASH_RESTAURANTS_AVAILABILITY, vars_, host=host),
        ):
            payload, ok = optional(read, None)
            if ok and isinstance(payload, dict):
                return payload
        return None

    def availability_slots(self, url: str | dict, date: str, people: int = 2, locale: str = "tw", time: str = "18:00") -> list[dict]:
        url = url.get("url") or url.get("id") if isinstance(url, dict) else url
        rid = restaurant_id(url)
        if not rid or not _RID_RE.match(rid):
            return []
        payload = self._availability(url, rid, date, time, people, locale)
        return _parse_availability_slots(payload, rid, base_time=time) if payload else []

    def seat_reads(self, venue, days, sizes, time=None):
        """One read for each party size, with the times near the hour on every day."""
        url, clock = venue.get("url") or "", time or "19:00"
        rid = restaurant_id(url)

        def read(size):
            first = _date.fromisoformat(days[0])
            payload = self._availability(url, rid, days[0], clock, size, "en", more_days=(_date.fromisoformat(days[-1]) - first).days)
            found = {}
            for row in ((payload or {}).get("data") or {}).get("availability") or []:
                for told in (row or {}).get("availabilityDays") or []:
                    day = (first + timedelta(days=int(told.get("dayOffset") or 0))).isoformat()
                    part = {"data": {"availability": [{**row, "availabilityDays": [told]}]}}
                    times = sorted({slot["time"] for slot in _parse_availability_slots(part, rid, base_time=clock)})
                    why = _no_times_reasons(part, rid)
                    # Nothing near this hour does not speak for the rest of the day.
                    if day in days and (times or why and not why & _EMPTY_HOUR):
                        found[day, size] = dict.fromkeys(times)
            return found
        return [partial(read, size) for size in sizes] if rid and _RID_RE.match(rid) else []

    def day_times(self, url: str, date: str, people: int = 2, locale: str = "tw", time: str = "18:00") -> tuple[list[dict], str | None]:
        """Times on sale nearest the hour, or why the day has none.

        A free asked time is always among them. Only an empty hour leads to the rest of the day."""
        rid = restaurant_id(url)
        if not rid or not _RID_RE.match(rid):
            return [], None

        def ask(clock):
            payload = self._availability(url, rid, date, clock, people, locale)
            return (_parse_availability_slots(payload, rid, base_time=clock), _no_times_reasons(payload, rid)) if payload else ([], set())

        slots, why = ask(time)
        if slots or not why or not why <= _EMPTY_HOUR:
            return slots, None if slots else next((_NO_TIMES[reason] for reason in sorted(why) if reason in _NO_TIMES), None)
        with ThreadPoolExecutor(max_workers=3) as pool:
            rest = list(pool.map(ask, _other_hours(time)))
        found = {slot["time"]: slot for more, _ in rest for slot in more}
        empty = all(reasons and reasons <= _EMPTY_HOUR for _, reasons in rest)
        return [found[clock] for clock in sorted(found)], "sold_out" if empty else None


def create_catalog() -> OpenTableCatalog:
    return OpenTableCatalog()


def booking_check(args, *, catalog: OpenTableCatalog | None = None) -> dict:
    """Pre-check OpenTable availability via BrowserSession GraphQL; booking uses Muse connector or web."""
    locale = getattr(args, "locale", "tw")
    rid = restaurant_id(getattr(args, "url", None))
    if not rid:
        raise ValueError("A valid OpenTable restaurant URL or id is required.")
    target = booking_link(args.url, locale)
    date = getattr(args, "date", None)
    time_ = getattr(args, "time", None) or "18:00"
    people = getattr(args, "people", 2) or 2
    try:
        slots, why = (catalog or create_catalog()).day_times(target, date, people, locale=locale, time=time_) if date else ([], None)
    except HTTPError as error:
        if error.code != 403:
            raise
        slots, why = [], None  # only its seats are closed to programs. Its search and reviews still answer
    wanted = getattr(args, "time", None)
    status, reason = ("checked", None) if slots else REASONS.get(why, ("connector_recommended", None))
    return {
        "provider": "opentable",
        "id": rid,
        "provider_id": f"opentable:{rid}",
        "date": date,
        "time": wanted,
        "people": people,
        "booking_url": target,
        "form_url": target,
        "guest_booking": True,
        "account_required": False,
        "slots": slots,
        "slot_available": any(slot["time"] == wanted for slot in slots) if wanted and (slots or status == "unavailable") else None,
        "status": "ok" if slots or why else "unsupported",
        "availability_status": status,
        **({"availability_reason": reason} if reason else {}),
        "checked_at": _utc_now_iso(),
        "note": (
            "Read-only check via OpenTable GraphQL. For booking/cancellation, use Muse's built-in "
            "OpenTable connector or open booking_url."
        ),
    }

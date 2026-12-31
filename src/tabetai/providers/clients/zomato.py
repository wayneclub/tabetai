"""Pure-HTTP client and parsers for Zomato public webroutes (``www.zomato.com``).

All HTTP calls leave through ``tabetai.providers.transport.web.urlopen`` so host
pacing (``host_turn``), per-provider cooldowns, and keep-alive reuse apply
uniformly. Read-only discovery/detail/menu/photo/review responses reuse
``DiskCache("answers")`` and ``web.one_reader``; live availability calls
(``get_time_slots``, ``book`` page) are never cached.
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.parse
import urllib.request
from typing import Any

from tabetai.providers.clients import listing
from tabetai.providers.transport import reading, web
from tabetai.providers.transport.disk_cache import DiskCache
from tabetai.providers.transport.errors import status_error

PROVIDER = "zomato"
BASE_URL = "https://www.zomato.com"
ALLOWED_HOSTS = frozenset({"www.zomato.com", "zomato.com"})
IMAGE_HOSTS = frozenset({"b.zmtcdn.com", "maps.zomato.com"})
DEFAULT_TIMEOUT_S = 15.0
CSRF_TTL_S = 600.0
DEFAULT_TIMEZONE = "Asia/Dubai"

_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# UAE cities served by Zomato (with multilingual aliases).
CITY_SLUGS: dict[str, str] = {
    "dubai": "dubai",
    "dxb": "dubai",
    "杜拜": "dubai",
    "迪拜": "dubai",
    "ドバイ": "dubai",
    "두바이": "dubai",
    "دبي": "dubai",
    "abudhabi": "abudhabi",
    "abu dhabi": "abudhabi",
    "abu-dhabi": "abudhabi",
    "auh": "abudhabi",
    "阿布達比": "abudhabi",
    "阿布扎比": "abudhabi",
    "アブダビ": "abudhabi",
    "아부다비": "abudhabi",
    "أبوظبي": "abudhabi",
    "sharjah": "sharjah",
    "沙迦": "sharjah",
    "ajman": "ajman",
    "阿治曼": "ajman",
    "ras al khaimah": "ras-al-khaimah",
    "ras-al-khaimah": "ras-al-khaimah",
    "rak": "ras-al-khaimah",
    "哈伊馬角": "ras-al-khaimah",
}

# Verified hrefLang prefixes served by Zomato.
SUPPORTED_LANG_PREFIXES = frozenset({
    "hi", "bn", "te", "ta", "kn", "mr", "gu", "pa", "ml", "or", "hi-en", "es",
})

ACCEPT_LANGUAGE_MAP: dict[str, str] = {
    "en": "en-US,en;q=0.9",
    "en-us": "en-US,en;q=0.9",
    "en-gb": "en-GB,en;q=0.9",
    "hi": "hi-IN,hi;q=0.9,en;q=0.8",
    "es": "es-ES,es;q=0.9,en;q=0.8",
    "bn": "bn-IN,bn;q=0.9,en;q=0.8",
    "te": "te-IN,te;q=0.9,en;q=0.8",
    "ta": "ta-IN,ta;q=0.9,en;q=0.8",
    "kn": "kn-IN,kn;q=0.9,en;q=0.8",
    "mr": "mr-IN,mr;q=0.9,en;q=0.8",
    "gu": "gu-IN,gu;q=0.9,en;q=0.8",
    "pa": "pa-IN,pa;q=0.9,en;q=0.8",
    "ml": "ml-IN,ml;q=0.9,en;q=0.8",
    "or": "or-IN,or;q=0.9,en;q=0.8",
    "tw": "zh-TW,zh;q=0.9,en;q=0.8",
    "zh-tw": "zh-TW,zh;q=0.9,en;q=0.8",
    "cn": "zh-CN,zh;q=0.9,en;q=0.8",
    "zh-cn": "zh-CN,zh;q=0.9,en;q=0.8",
    "ja": "ja-JP,ja;q=0.9,en;q=0.8",
    "ko": "ko-KR,ko;q=0.9,en;q=0.8",
    "ar": "ar-AE,ar;q=0.9,en;q=0.8",
}

SORT_MAP: dict[str, str] = {
    "popular": "popularity_desc",
    "popularity": "popularity_desc",
    "popularity_desc": "popularity_desc",
    "rating": "rating_desc",
    "rating_desc": "rating_desc",
    "reviews": "rating_desc",
    "price_asc": "cost_asc",
    "cost_asc": "cost_asc",
    "price_desc": "cost_desc",
    "cost_desc": "cost_desc",
    "distance": "distance_asc",
    "distance_asc": "distance_asc",
}

MEAL_WINDOWS: dict[str, tuple[int, int]] = {
    "breakfast": (6 * 60, 11 * 60),
    "brunch": (10 * 60, 15 * 60),
    "lunch": (11 * 60, 16 * 60),
    "dinner": (17 * 60, 23 * 60 + 59),
}

_RESERVED_SEGMENTS = frozenset({
    "restaurants", "collections", "photos", "menu", "reviews", "book", "info", "order",
    "webroutes", "users", "ncr", "india", "hi", "bn", "te", "ta", "kn", "mr", "gu",
    "pa", "ml", "or", "hi-en", "es",
})

_AMOUNT_RE = re.compile(r"([A-Z]{3})\s*([0-9][0-9,]*)")
_VOTES_RE = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*([KkMm])?")

_DISK = DiskCache("answers")


def lang_prefix(locale: str | None) -> str:
    """Return the Zomato URL language prefix when supported, else empty string."""
    code = (locale or "").strip().lower().replace("_", "-")
    if code in SUPPORTED_LANG_PREFIXES:
        return code
    short = code.split("-", 1)[0]
    return short if short in SUPPORTED_LANG_PREFIXES else ""


def accept_language(locale: str | None) -> str:
    """Map a Tabetai locale to an HTTP ``Accept-Language`` header value."""
    code = (locale or "en").strip().lower().replace("_", "-")
    return ACCEPT_LANGUAGE_MAP.get(code) or ACCEPT_LANGUAGE_MAP.get(code.split("-", 1)[0], "en-US,en;q=0.9")


def resolve_city_slug(area: str | None) -> str | None:
    """Resolve an area or city label to a Zomato UAE city slug."""
    if not area:
        return None
    cleaned = re.sub(r"\s+", " ", str(area).strip().lower())
    if cleaned in CITY_SLUGS:
        return CITY_SLUGS[cleaned]
    first = re.split(r"[,、/]", cleaned, maxsplit=1)[0].strip()
    if first in CITY_SLUGS:
        return CITY_SLUGS[first]
    for alias, slug in CITY_SLUGS.items():
        if alias in cleaned:
            return slug
    return None


def resolve_sort(sort: str | None) -> str | None:
    """Map a Tabetai sort key to Zomato's ``sort`` filter value."""
    if not sort:
        return None
    return SORT_MAP.get(str(sort).strip().lower())


def _is_valid_host(parsed: urllib.parse.SplitResult) -> bool:
    """Validate host and reject URLs containing embedded usernames or passwords."""
    if parsed.scheme not in ("http", "https"):
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    return (parsed.hostname or "").lower() in ALLOWED_HOSTS


def slug_of(value: str | None) -> str | None:
    """Extract canonical ``<city>/<restaurant-slug>`` from a Zomato URL or path.

    Returns ``None`` for non-Zomato URLs, URLs with embedded credentials, or
    city/collection listing pages.
    """
    if not value:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    if raw.startswith("http://") or raw.startswith("https://"):
        parsed = urllib.parse.urlsplit(raw)
        if not _is_valid_host(parsed):
            return None
        path = parsed.path
    elif raw.startswith("/"):
        path = urllib.parse.urlsplit(raw).path
    else:
        path = "/" + raw.strip("/")

    parts = [p for p in path.split("/") if p]
    if parts and parts[0].lower() in SUPPORTED_LANG_PREFIXES:
        parts = parts[1:]
    if len(parts) < 2:
        return None
    city, slug = parts[0].lower(), parts[1].lower()
    if city in _RESERVED_SEGMENTS or slug in _RESERVED_SEGMENTS:
        return None
    if slug.endswith("-restaurants") or not re.fullmatch(r"[a-z0-9][a-z0-9\-]*", city):
        return None
    if not re.fullmatch(r"[a-z0-9][a-z0-9\-]*", slug):
        return None
    return f"{city}/{slug}"


def restaurant_url(slug_or_url: str | None, tab: str = "info", locale: str | None = None) -> str | None:
    """Build a canonical HTTPS Zomato restaurant URL."""
    slug = slug_of(slug_or_url)
    if not slug:
        return None
    prefix = lang_prefix(locale)
    lead = f"/{prefix}" if prefix else ""
    suffix = f"/{tab.strip('/')}" if tab else ""
    return f"{BASE_URL}{lead}/{slug}{suffix}"


def _clean_image_url(url: str | None) -> str | None:
    """Return a clean high-resolution Zomato CDN URL without crop/thumb query params."""
    if not url or not isinstance(url, str):
        return None
    raw = url.strip()
    if not raw.startswith("https://"):
        return None
    parsed = urllib.parse.urlsplit(raw)
    if (parsed.hostname or "").lower() not in IMAGE_HOSTS:
        return None
    if "square_zomato_logo" in parsed.path or "/o2_assets/" in parsed.path:
        return None
    # Strip thumbnail fit/crop query parameters to get the original image bytes.
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))


def _parse_votes(raw: Any) -> int | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return int(raw)
    text = str(raw).strip().replace(",", "")
    if not text or text == "-":
        return None
    m = _VOTES_RE.match(text)
    if not m:
        return None
    num = float(m.group(1))
    suffix = (m.group(2) or "").lower()
    if suffix == "k":
        num *= 1000
    elif suffix == "m":
        num *= 1_000_000
    return int(round(num))


def _parse_rating(raw: Any) -> float | None:
    if raw is None or isinstance(raw, bool):
        return None
    text = str(raw).strip()
    if not text or text in ("-", "NEW", "New"):
        return None
    try:
        val = float(text)
    except ValueError:
        return None
    return val if 0.0 < val <= 5.0 else None


def _parse_amount(text: str | None) -> tuple[str | None, int | None]:
    """Parse ``'AED 270 for two'`` -> ``('AED', 270)``."""
    if not text:
        return None, None
    m = _AMOUNT_RE.search(str(text))
    if not m:
        return None, None
    currency = m.group(1).upper()
    try:
        amount = int(m.group(2).replace(",", ""))
    except ValueError:
        return currency, None
    return currency, amount


def _cuisine_slug(genre: str | None) -> str | None:
    if not genre:
        return None
    cleaned = re.sub(r"[^a-z0-9\s\-]", "", str(genre).strip().lower())
    cleaned = re.sub(r"\s+", "-", cleaned).strip("-")
    return cleaned or None


def _check_json_response(url: str, status: int, body: str) -> dict[str, Any] | list[Any]:
    reading.reject_html(body.encode("utf-8"), url, "Zomato", provider=PROVIDER, record_refusal=True)
    if status >= 400:
        if status == 429:
            web.limited(PROVIDER)
        raise status_error(url, status, f"Zomato HTTP {status}")
    try:
        return json.loads(body)
    except json.JSONDecodeError as exc:
        raise status_error(url, 502, f"Zomato returned invalid JSON: {exc}") from exc


def _merge_cookies(existing: dict[str, str], headers: Any) -> dict[str, str]:
    merged = dict(existing)
    raw_cookies = headers.get_all("Set-Cookie") if hasattr(headers, "get_all") else []
    for header in raw_cookies or []:
        first = header.split(";", 1)[0].strip()
        if "=" in first:
            name, val = first.split("=", 1)
            merged[name.strip()] = val.strip()
    return merged


def _cookie_header(cookies: dict[str, str]) -> str:
    return "; ".join(f"{k}={v}" for k, v in cookies.items())


def _applied_filters(meta: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract already-applied non-base filters (such as ``cuisine_id``) from ``meta``."""
    fi = meta.get("filterInfo") or {}
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    sources = list(fi.get("railFilters") or [])
    vtv = (fi.get("modalFilters") or {}).get("verticalTabsValue") or {}
    for key in ("cuisine_modal", "rating_modal", "cft_modal"):
        items = vtv.get(key)
        if isinstance(items, list):
            sources.extend(items)
    for item in sources:
        if not isinstance(item, dict) or not item.get("isApplied"):
            continue
        ftype = str(item.get("filterType") or "")
        fval = str(item.get("filterValue") or "")
        if ftype in ("", "category_sheet", "context", "sort"):
            continue
        key_pair = (ftype, fval)
        if key_pair in seen:
            continue
        seen.add(key_pair)
        out.append({
            "filterType": ftype,
            "filterValue": fval,
            "isApplied": True,
            "postKey": item.get("postKey") or "",
        })
    return out


class ZomatoClient:
    """Pure-HTTP client for Zomato webroutes."""

    def __init__(self, *, timeout: float = DEFAULT_TIMEOUT_S, opener=None):
        self._timeout = timeout
        self._opener = opener
        self._lock = threading.Lock()
        self._csrf: str = ""
        self._csrf_expires: float = 0.0
        self._cookies: dict[str, str] = {}

    def _raw_request(
        self,
        url: str,
        *,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        body: bytes | None = None,
    ) -> tuple[int, str, Any]:
        req_headers = {
            "User-Agent": _USER_AGENT,
            "Accept": "application/json, text/plain, */*",
            **(headers or {}),
        }
        if self._opener is not None:
            return self._opener(url, method=method, headers=req_headers, body=body, timeout=self._timeout)
        req = urllib.request.Request(url, data=body, headers=req_headers, method=method)
        with web.urlopen(req, timeout=self._timeout, provider=PROVIDER) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return int(getattr(resp, "status", 200)), raw, resp.headers

    def get_csrf(self, locale: str | None = None) -> tuple[str, str]:
        """Return ``(csrf_token, cookie_header)``, cached in memory for 10 minutes."""
        now = time.monotonic()
        with self._lock:
            if self._csrf and now < self._csrf_expires:
                return self._csrf, _cookie_header(self._cookies)
        url = f"{BASE_URL}/webroutes/auth/csrf"
        status, body, headers = self._raw_request(
            url,
            headers={"Accept-Language": accept_language(locale)},
        )
        data = _check_json_response(url, status, body)
        token = data.get("csrf", "") if isinstance(data, dict) else ""
        if not token:
            raise status_error(url, 502, "Zomato CSRF token missing")
        with self._lock:
            self._csrf = token
            self._csrf_expires = time.monotonic() + CSRF_TTL_S
            self._cookies = _merge_cookies(self._cookies, headers)
            return self._csrf, _cookie_header(self._cookies)

    def get_page(
        self,
        page_url: str,
        *,
        locale: str | None = None,
        cache_s: float = reading.PAGE_S,
    ) -> dict[str, Any]:
        """Fetch a Zomato page JSON via ``GET /webroutes/getPage``."""
        prefix = lang_prefix(locale)
        clean_path = page_url if page_url.startswith("/") else f"/{page_url}"
        if prefix and not clean_path.startswith(f"/{prefix}/"):
            localized_path = f"/{prefix}{clean_path}"
        else:
            localized_path = clean_path
        encoded = urllib.parse.quote(localized_path, safe="/?=&")
        url = f"{BASE_URL}/webroutes/getPage?page_url={encoded}"
        cache_key = f"zomato:getPage:{localized_path}"

        def _fetch() -> dict[str, Any]:
            if cache_s > 0 and (cached := _DISK.read(cache_key)):
                text, _ = cached
                return json.loads(text)
            status, body, _ = self._raw_request(
                url,
                headers={
                    "Accept-Language": accept_language(locale),
                    "Referer": f"{BASE_URL}{localized_path}",
                },
            )
            data = _check_json_response(url, status, body)
            if not isinstance(data, dict):
                raise status_error(url, 502, "Zomato getPage returned unexpected shape")
            if cache_s > 0 and status == 200:
                _DISK.write(cache_key, json.dumps(data, ensure_ascii=False), cache_s)
            return data

        if cache_s > 0:
            with web.one_reader(cache_key):
                return _fetch()
        return _fetch()

    def search_home(
        self,
        location: dict[str, Any],
        metadata: dict[str, Any],
        *,
        sort: str | None = None,
        extra_filters: list[dict[str, Any]] | None = None,
        context: str = "dineout",
        locale: str | None = None,
    ) -> dict[str, Any]:
        """Fetch filtered/sorted/paginated results via ``POST /webroutes/search/home``."""
        csrf, cookie = self.get_csrf(locale=locale)
        applied = [
            {
                "filterType": "category_sheet",
                "filterValue": "go_out_home",
                "isHidden": True,
                "isApplied": True,
                "postKey": '{"category_context":"go_out_home"}',
            },
            {
                "filterType": "context",
                "filterValue": "dineout_home",
                "isHidden": True,
                "isApplied": True,
                "postKey": '{"context":"dineout_home"}',
            },
        ]
        # Preserve active filters from the page metadata (e.g. cuisine_id on /restaurants/italian).
        seen_filters = {(f["filterType"], str(f["filterValue"])) for f in applied}
        for existing in _applied_filters(metadata):
            pair = (existing["filterType"], str(existing["filterValue"]))
            if pair not in seen_filters:
                applied.append(existing)
                seen_filters.add(pair)
        z_sort = resolve_sort(sort)
        if z_sort:
            applied.append({
                "filterType": "sort",
                "filterValue": z_sort,
                "isApplied": True,
                "postKey": json.dumps({"sort": z_sort}),
            })
        if extra_filters:
            for item in extra_filters:
                pair = (str(item.get("filterType") or ""), str(item.get("filterValue") or ""))
                if pair not in seen_filters:
                    applied.append(item)
                    seen_filters.add(pair)

        filters_obj = {
            "searchMetadata": {
                "previousSearchParams": metadata.get("previousSearchParams", ""),
                "postbackParams": metadata.get("postbackParams", ""),
                "totalResults": metadata.get("totalResults", 0),
                "hasMore": bool(metadata.get("hasMore", False)),
                "getInactive": bool(metadata.get("getInactive", False)),
            },
            "dineoutAdsMetaData": {},
            "appliedFilter": applied,
            "urlParamsForSearch": {},
        }
        payload = {
            "context": context,
            "filters": json.dumps(filters_obj),
            "addressId": location.get("addressId", 0),
            "entityId": location.get("entityId", 51),
            "entityType": location.get("entityType", "city"),
            "locationType": location.get("locationType", ""),
            "isOrderLocation": location.get("isOrderLocation", 1),
            "cityId": location.get("cityId", 51),
            "latitude": str(location.get("latitude", "25.1281900000000000")),
            "longitude": str(location.get("longitude", "55.2272400000000000")),
            "userDefinedLatitude": location.get("userDefinedLatitude", 25.12819),
            "userDefinedLongitude": location.get("userDefinedLongitude", 55.22724),
            "entityName": location.get("entityName", "Dubai"),
            "orderLocationName": location.get("orderLocationName", "Dubai"),
            "cityName": location.get("cityName", "Dubai"),
            "countryId": location.get("countryId", 214),
            "countryName": location.get("countryName", "UAE"),
            "displayTitle": location.get("displayTitle", "Dubai"),
            "o2Serviceable": bool(location.get("o2Serviceable", True)),
            "placeId": str(location.get("placeId", "8465")),
            "cellId": str(location.get("cellId", "4494426823840497664")),
            "deliverySubzoneId": location.get("deliverySubzoneId", 0),
            "placeType": location.get("placeType", "DSZ"),
            "placeName": location.get("placeName", "Dubai"),
            "isO2City": bool(location.get("isO2City", True)),
            "fetchFromGoogle": False,
            "fetchedFromCookie": False,
            "isO2OnlyCity": False,
            "address_template": [],
            "otherRestaurantsUrl": "",
        }
        url = f"{BASE_URL}/webroutes/search/home"
        headers = {
            "Content-Type": "application/json",
            "Accept-Language": accept_language(locale),
            "x-zomato-csrft": csrf,
            "Referer": f"{BASE_URL}/{resolve_city_slug(location.get('cityName') or 'Dubai') or 'dubai'}/restaurants",
            "Origin": BASE_URL,
        }
        if cookie:
            headers["Cookie"] = cookie
        status, body, _ = self._raw_request(
            url,
            method="POST",
            headers=headers,
            body=json.dumps(payload).encode("utf-8"),
        )
        data = _check_json_response(url, status, body)
        if not isinstance(data, dict):
            raise status_error(url, 502, "Zomato search/home returned unexpected shape")
        return data

    def auto_suggest(
        self,
        query: str,
        location: dict[str, Any],
        *,
        context: str = "dineout",
        locale: str | None = None,
    ) -> list[dict[str, Any]]:
        """Query ``GET /webroutes/search/autoSuggest`` for dishes/cuisines/restaurants."""
        params = {
            "addressId": location.get("addressId", 0),
            "entityId": location.get("entityId", 51),
            "entityType": location.get("entityType", "city"),
            "cityId": location.get("cityId", 51),
            "latitude": location.get("userDefinedLatitude", 25.12819),
            "longitude": location.get("userDefinedLongitude", 55.22724),
            "entityName": location.get("entityName", "Dubai"),
            "cityName": location.get("cityName", "Dubai"),
            "countryId": location.get("countryId", 214),
            "countryName": location.get("countryName", "UAE"),
            "placeId": location.get("placeId", "8465"),
            "cellId": location.get("cellId", "4494426823840497664"),
            "q": query,
            "context": context,
        }
        url = f"{BASE_URL}/webroutes/search/autoSuggest?{urllib.parse.urlencode(params)}"
        status, body, _ = self._raw_request(
            url,
            headers={"Accept-Language": accept_language(locale)},
        )
        data = _check_json_response(url, status, body)
        if isinstance(data, dict):
            return list(data.get("results") or [])
        return []

    def get_time_slots(
        self,
        res_id: str | int,
        date_str: str,
        party_size: int = 2,
        *,
        locale: str | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch live table-booking slots via ``GET /webroutes/book/getTimeSlots``.

        Never cached.
        """
        csrf, cookie = self.get_csrf(locale=locale)
        params = urllib.parse.urlencode({
            "resId": str(res_id),
            "date": date_str,
            "partySize": str(max(1, int(party_size))),
        })
        url = f"{BASE_URL}/webroutes/book/getTimeSlots?{params}"
        headers = {
            "Accept-Language": accept_language(locale),
            "x-zomato-csrft": csrf,
        }
        if cookie:
            headers["Cookie"] = cookie
        status, body, _ = self._raw_request(url, headers=headers)
        data = _check_json_response(url, status, body)
        return data if isinstance(data, list) else []


def _area_genre(area: str, genre: str) -> str | None:
    """District, then cuisine. "Al Barsha, Dubai" names its city last."""
    return " / ".join(part for part in (area.split(",")[0].strip(), genre) if part) or None


def _per_guest(place: dict[str, Any], amount: float | None) -> None:
    """The price as every other platform states it. Zomato writes "AED 470 for two people (approx.) with alcohol"."""
    if amount:
        place["price_min"] = place["price_max"] = round(amount)
        place["price_text"] = place["average_price_text"] = f"{place.get('currency') or 'AED'} {round(amount):,}"


def _parse_search_item(item: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(item, dict) or item.get("type") != "restaurant":
        return None
    info = item.get("info") or {}
    name = str(info.get("name") or "").strip()
    if not name:
        return None
    click_url = (item.get("cardAction") or {}).get("clickUrl") or ""
    slug = slug_of(click_url)
    res_id = str(info.get("resId") or "").strip()
    if not slug:
        return None

    rating_obj = info.get("rating") or {}
    dining_obj = ((info.get("ratingNew") or {}).get("ratings") or {}).get("DINING") or {}
    rating = _parse_rating(dining_obj.get("ratingV2") or rating_obj.get("aggregate_rating"))
    reviews = _parse_votes(dining_obj.get("reviewCount") or rating_obj.get("votes"))

    cft_text = (info.get("cft") or {}).get("text") or ""
    cfo_text = (info.get("cfo") or {}).get("text") or ""
    currency, cft_val = _parse_amount(cft_text)
    cfo_cur, cfo_val = _parse_amount(cfo_text)
    currency = currency or cfo_cur

    locality = info.get("locality") or {}
    area_name = str(locality.get("name") or "").strip()
    address = str(locality.get("address") or "").strip()

    cuisines = [
        str(c.get("name") or "").strip()
        for c in (info.get("cuisine") or [])
        if isinstance(c, dict) and c.get("name")
    ]
    genre = ", ".join(cuisines)

    photo_raw = (info.get("image") or {}).get("url") or (info.get("o2FeaturedImage") or {}).get("url")
    photo_url = _clean_image_url(photo_raw)

    timing = info.get("timing") or {}
    timing_text = str(timing.get("text") or "").strip()

    row: dict[str, Any] = {
        "provider": PROVIDER,
        "id": res_id or slug,
        "res_id": res_id,
        "slug": slug,
        "name": name,
        "url": restaurant_url(slug),
        "rating": rating,
        "rating_scale": 5,
        "reviews": reviews,
        "genre": genre,
        "cuisine": genre or None,
        "cuisines": cuisines,
        "area": area_name,
        "area_genre": _area_genre(area_name, genre),
        "address": address,
        "photo_url": photo_url,
        "price_for_two": cft_text,
        "currency": currency,
        "opening_hours": timing_text,
    }
    _per_guest(row, cfo_val if cfo_val is not None else cft_val and cft_val / 2)
    return row


def parse_search_response(data: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Parse either ``getPage`` or ``search/home`` payloads into ``(rows, meta)``."""
    if not isinstance(data, dict):
        return [], {}
    sections = data.get("sections") or (data.get("page_data") or {}).get("sections") or {}
    items = sections.get("SECTION_SEARCH_RESULT") or []
    rows = [row for item in items if (row := _parse_search_item(item))]
    meta_raw = (sections.get("SECTION_SEARCH_META_INFO") or {}).get("searchMetaData") or {}
    raw_loc = data.get("location") or {}
    location = raw_loc.get("currentLocation") if isinstance(raw_loc.get("currentLocation"), dict) else raw_loc
    meta = {
        "totalResults": int(meta_raw.get("totalResults") or 0),
        "hasMore": bool(meta_raw.get("hasMore", False)),
        "previousSearchParams": meta_raw.get("previousSearchParams") or "",
        "postbackParams": meta_raw.get("postbackParams") or "",
        "getInactive": bool(meta_raw.get("getInactive", False)),
        "filterInfo": meta_raw.get("filterInfo") or {},
        "location": location if isinstance(location, dict) else {},
    }
    return rows, meta


def parse_auto_suggest(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Parse ``autoSuggest`` restaurant entries into normalized listing rows."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in results or []:
        if not isinstance(item, dict) or item.get("entityType") != "restaurant":
            continue
        click_url = (item.get("actionInfo") or {}).get("clickUrl") or ""
        if not slug_of(click_url):
            continue
        wrapped = {
            "type": "restaurant",
            "info": item.get("info") or {},
            "cardAction": {"clickUrl": click_url},
        }
        row = _parse_search_item(wrapped)
        if row and row["slug"] not in seen:
            seen.add(row["slug"])
            out.append(row)
    return out


def filter_and_sort_rows(
    rows: list[dict[str, Any]],
    *,
    keyword: str | None = None,
    cuisine: str | None = None,
    min_price: int | None = None,
    max_price: int | None = None,
    min_rating: float | None = None,
    sort: str | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Refine parsed search rows client-side by keyword, cuisine, price, rating, sort, limit."""
    out = list(rows)
    if keyword:
        kw = listing.folded(keyword)
        out = [r for r in out if any(kw in listing.folded(r.get(k)) for k in ("name", "genre", "area", "address"))]
    if cuisine:
        cu = str(cuisine).strip().lower()
        out = [r for r in out if cu in (r.get("genre") or "").lower()]
    if min_rating is not None:
        out = [r for r in out if r.get("rating") is not None and r["rating"] >= float(min_rating)]
    if min_price is not None:
        out = [r for r in out if r.get("price_min") is not None and r["price_min"] >= int(min_price)]
    if max_price is not None:
        out = [r for r in out if r.get("price_max") is not None and r["price_max"] <= int(max_price)]

    z_sort = resolve_sort(sort)
    if z_sort == "rating_desc":
        out.sort(key=lambda r: (-(r.get("rating") or 0.0), -(r.get("reviews") or 0)))
    elif z_sort == "cost_asc":
        out.sort(key=lambda r: (r.get("price_min") is None, r.get("price_min") or 0))
    elif z_sort == "cost_desc":
        out.sort(key=lambda r: (r.get("price_max") is None, -(r.get("price_max") or 0)))
    elif sort and str(sort).strip().lower() == "reviews":
        out.sort(key=lambda r: -(r.get("reviews") or 0))

    if limit is not None and limit > 0:
        out = out[:limit]
    return out


def parse_detail(data: dict[str, Any], slug: str, locale: str | None = None) -> dict[str, Any]:
    """Parse ``getPage`` ``/<city>/<slug>/info`` into the shared venue detail contract."""
    page_data = (data or {}).get("page_data") or {}
    sections = page_data.get("sections") or {}
    basic = sections.get("SECTION_BASIC_INFO") or {}
    contact = sections.get("SECTION_RES_CONTACT") or {}
    details = sections.get("SECTION_RES_DETAILS") or {}
    carousel = sections.get("SECTION_IMAGE_CAROUSEL") or {}
    images_ent = ((data or {}).get("entities") or {}).get("IMAGES") or {}

    name = str(basic.get("name") or "").strip()
    res_id = str(basic.get("res_id") or "").strip()
    rating_obj = basic.get("rating") or {}
    dining_obj = ((basic.get("rating_new") or {}).get("ratings") or {}).get("DINING") or {}
    rating = _parse_rating(dining_obj.get("ratingV2") or rating_obj.get("aggregate_rating"))
    reviews = _parse_votes(dining_obj.get("reviewCount") or rating_obj.get("votes"))

    genre = str(basic.get("cuisine_string") or "").strip()
    cuisines = [c.strip() for c in genre.split(",") if c.strip()]

    address = str(contact.get("address") or "").strip()
    locality = str(contact.get("locality_verbose") or contact.get("city_name") or "").strip()
    telephone = str((contact.get("phoneDetails") or {}).get("phoneStr") or "").split(",")[0].strip() or None

    geo: dict[str, float] | None = None
    try:
        lat = float(contact.get("latitude"))
        lng = float(contact.get("longitude"))
        if lat or lng:
            geo = {"lat": lat, "lng": lng}
    except (TypeError, ValueError):
        geo = None

    # Hero photos from carousel entities (preserving order, deduplicated).
    hero_photos: list[str] = []
    seen_photos: set[str] = set()
    for ent in carousel.get("entities") or []:
        for img_id in ent.get("entity_ids") or []:
            img_obj = images_ent.get(img_id) or {}
            clean = _clean_image_url(img_obj.get("url"))
            if clean and clean not in seen_photos:
                seen_photos.add(clean)
                hero_photos.append(clean)

    # Cost for two & accepted payments from SECTION_RES_DETAILS
    cft_text = ""
    cost_obj = details.get("CFT_DETAILS") or {}
    for entry in cost_obj.get("cfts") or []:
        if isinstance(entry, dict) and entry.get("title"):
            cft_text = str(entry["title"]).strip()
            break
    currency, cft_val = _parse_amount(cost_obj.get("cost_text_min_info") or cft_text)
    accepted_payments = str(cost_obj.get("accepted_payments") or "").strip()

    # Opening hours from SECTION_BASIC_INFO.timing
    timing_obj = basic.get("timing") or {}
    hour_parts: list[str] = []
    for entry in ((timing_obj.get("customised_timings") or {}).get("opening_hours") or []):
        if isinstance(entry, dict) and entry.get("timing"):
            days = str(entry.get("days") or "").strip()
            span = str(entry["timing"]).strip()
            hour_parts.append(f"{days}: {span}" if days else span)
    opening_hours = "; ".join(hour_parts) if hour_parts else str(timing_obj.get("timing_desc") or "").strip()

    # Highlights / features
    highlights: list[str] = []
    for item in ((details.get("HIGHLIGHTS") or {}).get("highlights") or []):
        if isinstance(item, dict) and item.get("text"):
            highlights.append(str(item["text"]).strip())

    # Dining offers
    offers: list[dict[str, Any]] = []
    for off in ((sections.get("SECTION_DINING_OFFERS_V2") or {}).get("offers") or []):
        if isinstance(off, dict) and off.get("title"):
            offers.append({
                "title": str(off["title"]).strip(),
                "subtitle": str(off.get("subtitle") or "").strip(),
                "heading": str(off.get("heading") or "").strip(),
            })

    # Navbar check for table booking support
    navbar = page_data.get("navbarSection") or []
    bookable = any(
        isinstance(n, dict) and "book" in str(n.get("title") or "").lower()
        for n in navbar
    )

    detail: dict[str, Any] = {
        "provider": PROVIDER,
        "id": res_id or slug,
        "res_id": res_id,
        "slug": slug,
        "name": name,
        "url": restaurant_url(slug, "info", locale=locale),
        "booking_url": restaurant_url(slug, "book", locale=locale) if bookable else restaurant_url(slug, "info", locale=locale),
        "menu_url": restaurant_url(slug, "menu", locale=locale),
        "bookable": bookable,
        "rating": rating,
        "rating_scale": 5,
        "reviews": reviews,
        "genre": genre,
        "cuisine": genre or None,
        "cuisines": cuisines,
        "area": locality,
        "area_genre": _area_genre(locality, genre),
        "address": address,
        "telephone": telephone,
        "geo": geo,
        "photo_url": hero_photos[0] if hero_photos else None,
        "hero_photo_urls": hero_photos,
        "price_for_two": cft_text,
        "currency": currency,
        "hours": "\n".join(hour_parts) or None,  # `timing_desc` only says when it opens next
        "opening_hours": opening_hours,
        "accepted_payments": accepted_payments,
        "highlights": highlights,
        "offers": offers,
    }
    _per_guest(detail, cft_val and cft_val / 2)
    return detail


def parse_menu(data: dict[str, Any]) -> dict[str, Any]:
    """Parse ``getPage`` ``/<city>/<slug>/menu`` into structured items and menu board URLs."""
    sections = ((data or {}).get("page_data") or {}).get("sections") or {}
    text_items: list[dict[str, Any]] = []
    def emit(item,section=None):
        if not isinstance(item,dict): return
        nested=item.get("items") or item.get("menuItems")
        if isinstance(nested,list):
            category=item.get("name") or item.get("title") or section
            for child in nested: emit(child,category)
            return
        name=str(item.get("name") or item.get("title") or "").strip()
        if not name:return
        description=str(item.get("description") or item.get("desc") or "").strip()
        raw=item.get("display_price") if item.get("display_price") not in (None,"") else item.get("price")
        entry={"name":name,"name_original":name,"description":description,"description_original":description,
               "section":str(item.get("section") or item.get("category") or section or "").strip(),
               "source":"provider_menu"}
        if raw is not None and not isinstance(raw,(dict,list,bool)):
            entry["price_text"]=str(raw).strip()
            entry["price"]=str(raw).strip()
        if isinstance(item.get("currency"),str) and item["currency"]: entry["currency"]=item["currency"]
        for field in ("notes","variations","options","sold_out"):
            if field in item:entry[field]=item[field]
        text_items.append(entry)
    for item in ((sections.get("SECTION_TEXT_MENU") or {}).get("menuItems") or []): emit(item)

    menu_sections: list[dict[str, Any]] = []
    board_urls: list[str] = []
    seen: set[str] = set()
    for sec in ((sections.get("SECTION_IMAGE_MENU") or {}).get("menuItems") or []):
        if not isinstance(sec, dict):
            continue
        label = str(sec.get("label") or "").strip()
        pages: list[str] = []
        for page in sec.get("pages") or []:
            if isinstance(page,(dict,str)):
                clean = _clean_image_url(page.get("url") if isinstance(page,dict) else page)
                if clean:
                    if clean not in pages: pages.append(clean)
                    if clean not in seen:
                        seen.add(clean)
                        board_urls.append(clean)
        if pages:
            menu_sections.append({"label": label or None, "subtitle": str(sec.get("subtitle") or "").strip(), "pages": pages})

    return {
        "menu": text_items,
        "menu_sections": menu_sections,
        "menu_board_urls": board_urls,
        "menu_photos":board_urls,
        "menu_status":"partial" if text_items and board_urls else "loaded" if text_items else "image_only" if board_urls else "unavailable",
        "menu_scope":"provider_menu" if text_items else "menu_photos" if board_urls else "unavailable",
    }


def parse_photos(data: dict[str, Any]) -> list[str]:
    """Parse ``getPage`` ``/<city>/<slug>/photos`` into deduplicated high-res URLs."""
    images_ent = ((data or {}).get("entities") or {}).get("IMAGES") or {}
    urls: list[str] = []
    seen: set[str] = set()
    for img in images_ent.values():
        if not isinstance(img, dict):
            continue
        clean = _clean_image_url(img.get("url"))
        if clean and clean not in seen:
            seen.add(clean)
            urls.append(clean)
    return urls


def parse_reviews(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Parse ``getPage`` ``/<city>/<slug>/reviews`` into normalized review snippets."""
    revs = ((data or {}).get("entities") or {}).get("REVIEWS") or {}
    out: list[dict[str, Any]] = []
    for rev in revs.values():
        if not isinstance(rev, dict):
            continue
        text = str(rev.get("reviewText") or "").strip()
        if not text:
            continue
        out.append({
            "excerpt": text,
            "rating": _parse_rating(rev.get("ratingV2") or rev.get("rating")),
            "date": str(rev.get("timestamp") or "").strip(),
        })
    return out


def parse_booking_page(data: dict[str, Any]) -> dict[str, Any]:
    """Parse ``getPage`` ``/<city>/<slug>/book`` booking metadata."""
    sections = ((data or {}).get("page_data") or {}).get("sections") or {}
    tb = sections.get("SECTION_TABLE_BOOKING") or {}
    dates = [d for d in (tb.get("dates") or []) if isinstance(d, dict) and d.get("value")]
    return {
        "type": str(tb.get("type") or "").strip(),
        "notice": str(tb.get("restaurantNotice") or "").strip(),
        "unavailable_message": str(tb.get("bookingUnavailableMessage") or "").strip(),
        "dates": dates,
        "min_party_size": dates[0].get("minPartySize") if dates else None,
        "max_party_size": dates[0].get("maxPartySize") if dates else None,
    }


def _slot_minutes(hhmm: str) -> int | None:
    parts = hhmm.split(":")
    if len(parts) < 2:
        return None
    try:
        return int(parts[0]) * 60 + int(parts[1])
    except ValueError:
        return None


def parse_time_slots(slots: list[dict[str, Any]], *, meal: str | None = None) -> list[str]:
    """Normalize ``getTimeSlots`` entries to sorted unique ``HH:MM`` strings."""
    window = MEAL_WINDOWS.get((meal or "").strip().lower())
    out: set[str] = set()
    for slot in slots or []:
        if not isinstance(slot, dict):
            continue
        raw = str(slot.get("value") or "").strip()
        if not raw:
            continue
        hhmm = raw[:5]
        mins = _slot_minutes(hhmm)
        if mins is None:
            continue
        if window and not (window[0] <= mins <= window[1]):
            continue
        out.add(hhmm)
    return sorted(out)

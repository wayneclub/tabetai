"""Pure-HTTP client and parsers for Eat App (``eatapp.co``).

Read-only: fetches consumer directory/search listings, restaurant detail pages
(JSON-LD, gallery photos, menu links, experiences, coordinates), and live
reservation availability from ``/reserve/<slug>``. Never submits, modifies, or
cancels reservations.
"""

from __future__ import annotations

import html as html_lib
import json
import re
from typing import Any
from urllib.parse import urlencode, urljoin, urlsplit
import urllib.request
from zoneinfo import ZoneInfo

from tabetai.providers.clients import listing
from tabetai.providers.transport import reading, web
from tabetai.providers.transport.disk_cache import DiskCache
from tabetai.providers.transport.reading import Opener

PROVIDER = "eatapp"
ORIGIN_URL = "https://eatapp.co"
HOSTS = frozenset({"eatapp.co", "www.eatapp.co"})
IMAGE_HOSTS = ("eatapp.co", "www.eatapp.co", "ucarecdn.com")

# Directory pages support English (default) and Arabic (`/ar/...`).
DIRECTORY_LOCALES = ("en", "ar")
# Reserve / availability widget supports these 12 native locales (`?locale=`).
SUPPORTED_RESERVE_LOCALES = (
    "en", "ar", "fr", "es", "de", "ja", "ko", "zh", "it", "nl", "tr", "vi",
)
LOCALE_MAP = {
    "en": "en", "en-us": "en", "en-gb": "en",
    "ar": "ar", "ar-ae": "ar", "ar-sa": "ar",
    "fr": "fr", "fr-fr": "fr",
    "es": "es", "es-es": "es",
    "de": "de", "de-de": "de", "de-at": "de", "de-ch": "de",
    "ja": "ja", "ja-jp": "ja",
    "ko": "ko", "ko-kr": "ko",
    "zh": "zh", "zh-cn": "zh", "zh-hans": "zh", "cn": "zh",
    "zh-tw": "zh", "zh-hant": "zh", "zh-hk": "zh", "tw": "zh",
    "it": "it", "it-it": "it",
    "nl": "nl", "nl-nl": "nl", "nl-be": "nl",
    "tr": "tr", "tr-tr": "tr",
    "vi": "vi", "vi-vn": "vi",
}

REGION_PARAMS = {
    "dubai": "dubai", "杜拜": "dubai", "迪拜": "dubai", "دبي": "dubai",
    "abu dhabi": "abu-dhabi", "abu-dhabi": "abu-dhabi", "阿布達比": "abu-dhabi", "阿布扎比": "abu-dhabi", "أبو ظبي": "abu-dhabi",
}

DEFAULT_REGION_BY_MARKET = {
    "AE": "dubai",
}

REGION_TIMEZONES = {
    "dubai": "Asia/Dubai",
    "abu-dhabi": "Asia/Dubai",
}

# Maps common English/Chinese/Arabic cuisine terms to Eat App's `/<region>/<slug>-restaurants` pages.
CUISINE_SLUGS = {
    "african": "african",
    "afternoon tea": "afternoon-tea", "下午茶": "afternoon-tea",
    "american": "american", "美式": "american",
    "argentine": "argentine", "argentinian": "argentine",
    "asian": "asian", "亞洲": "asian", "亚洲": "asian",
    "australian": "australian",
    "bar": "bar", "酒吧": "bar",
    "barbecue": "barbecue", "bbq": "barbecue", "燒烤": "barbecue", "烧烤": "barbecue",
    "belgian": "belgian",
    "bistro": "bistro",
    "brazilian": "brazilian", "巴西": "brazilian",
    "british": "british", "英式": "british",
    "burgers": "burgers", "burger": "burgers", "漢堡": "burgers", "汉堡": "burgers",
    "californian": "californian",
    "chinese": "chinese", "中式": "chinese", "中餐": "chinese", "中華": "chinese",
    "contemporary": "contemporary",
    "contemporary american": "contemporary-american",
    "contemporary asian": "contemporary-asian",
    "contemporary european": "contemporary-european",
    "contemporary french": "contemporary-french",
    "contemporary indian": "contemporary-indian",
    "contemporary italian": "contemporary-italian",
    "contemporary japanese": "contemporary-japanese",
    "contemporary mexican": "contemporary-mexican",
    "continental": "continental",
    "cuban": "cuban",
    "dim sum": "dim-sum", "港式點心": "dim-sum", "點心": "dim-sum",
    "european": "european", "歐陸": "european",
    "filipino": "filipino",
    "finger food": "finger-food",
    "french": "french", "法式": "french", "法國": "french",
    "gastro": "gastro", "gastropub": "gastro",
    "georgian": "georgian",
    "german": "german", "德式": "german",
    "greek": "greek", "希臘": "greek",
    "hawaiian": "hawaiian",
    "indian": "indian", "印度": "indian",
    "indonesian": "indonesian", "印尼": "indonesian",
    "international": "international", "異國": "international",
    "iranian": "iranian", "persian": "persian", "波斯": "persian", "伊朗": "iranian",
    "irish": "irish",
    "italian": "italian", "義式": "italian", "義大利": "italian", "意大利": "italian",
    "japanese": "japanese", "日式": "japanese", "日本": "japanese", "日本料理": "japanese", "日料": "japanese",
    "korean": "korean", "韓式": "korean", "韓國": "korean", "韩餐": "korean",
    "latin american": "latin-american", "拉美": "latin-american",
    "lebanese": "lebanese", "黎巴嫩": "lebanese",
    "lounge": "lounge",
    "mediterranean": "mediterranean", "地中海": "mediterranean",
    "mexican": "mexican", "墨西哥": "mexican",
    "middle eastern": "middle-eastern", "中東": "middle-eastern", "中东": "middle-eastern",
    "moroccan": "moroccan", "摩洛哥": "moroccan",
    "nikkei": "nikkei",
    "organic": "organic", "有機": "organic",
    "pakistani": "pakistani", "巴基斯坦": "pakistani",
    "peruvian": "peruvian", "秘魯": "peruvian",
    "pizza": "pizzeria", "pizzeria": "pizzeria", "披薩": "pizzeria",
    "portuguese": "portuguese", "葡萄牙": "portuguese",
    "russian": "russian", "俄式": "russian",
    "scandinavian": "scandinavian", "北歐": "scandinavian",
    "seafood": "seafood", "海鮮": "seafood", "海鲜": "seafood",
    "singaporean": "singaporean", "新加坡": "singaporean",
    "spanish": "spanish", "西班牙": "spanish",
    "steak": "steakhouse", "steakhouse": "steakhouse", "牛排": "steakhouse",
    "sushi": "sushi", "壽司": "sushi", "寿司": "sushi",
    "tapas": "tapas",
    "tex-mex": "tex-mex",
    "thai": "thai", "泰式": "thai", "泰國": "thai",
    "turkish": "turkish", "土耳其": "turkish",
    "uzbek": "uzbek",
    "vegan": "vegan", "純素": "vegan",
    "vegetarian": "vegetarian", "素食": "vegetarian", "蔬食": "vegetarian",
    "wine bar": "wine-bar",
}

# Maps common Dubai neighbourhood aliases to Eat App's `/dubai/<slug>-restaurants` pages.
NEIGHBORHOOD_SLUGS = {
    "al barsha": "al-barsha-1", "al barsha 1": "al-barsha-1",
    "arabian ranches": "arabian-ranches",
    "barsha heights": "barsha-heights", "tecom": "barsha-heights",
    "bur dubai": "bur-dubai",
    "burj khalifa": "burj-khalifa",
    "business bay": "business-bay",
    "difc": "difc",
    "downtown": "downtown-dubai", "downtown dubai": "downtown-dubai", "市中心": "downtown-dubai",
    "dubai creek": "dubai-creek",
    "dubai design district": "dubai-design-district", "d3": "dubai-design-district",
    "dubai marina": "dubai-marina", "marina": "dubai-marina",
    "emirates hills": "emirates-hills",
    "habtoor city": "habtoor-city", "al habtoor city": "habtoor-city",
    "jebel ali": "jebel-ali",
    "jumeirah 3": "jumeirah-3",
    "jbr": "jumeirah-beach-residence-jbr", "jumeirah beach residence": "jumeirah-beach-residence-jbr",
    "jlt": "jumeirah-lake-towers-jlt", "jumeirah lake towers": "jumeirah-lake-towers-jlt",
    "meydan": "meydan",
    "nad al sheba": "nad-al-sheba",
    "oud metha": "oud-metha",
    "palm jumeirah": "palm-jumeirah", "the palm": "palm-jumeirah", "棕櫚島": "palm-jumeirah",
    "trade centre": "trade-centre-area", "trade centre area": "trade-centre-area",
    "warsan 2": "warsan-2",
}

_RESERVED_SLUGS = frozenset({
    "about-us", "blog", "careers", "contact", "contact-us", "for-restaurants",
    "guides", "login", "privacy", "privacy-policy", "reserve", "restaurants",
    "search", "sign-in", "sign-up", "terms", "terms-of-service",
    "dubai", "abu-dhabi", "cairo", "amman", "beirut", "bahrain", "alexandria",
    "ar", "en", "fr", "es", "de", "it", "ja", "ko", "zh", "nl", "tr", "vi",
})

_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_SLUG_PATH_RE = re.compile(
    r"^(?:/(?:ar|en|fr|es|de|ja|ko|zh|it|nl|tr|vi))?(?:/reserve)?/([a-z0-9][a-z0-9-]*)(?:/new)?/?$"
)
_TAG_RE = re.compile(r"<[^>]+>")
_JS_RESTAURANTS_RE = re.compile(r'var\s+restaurants\s*=\s*"((?:\\.|[^"\\])*)";')
_JS_PAGINATION_RE = re.compile(r'var\s+restaurantsPagination\s*=\s*"((?:\\.|[^"\\])*)";')
_JSONLD_RE = re.compile(
    r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.S | re.I,
)
_DATA_LAT_RE = re.compile(r'data-latitude=["\']([+-]?\d+(?:\.\d+)?)["\']')
_DATA_LNG_RE = re.compile(r'data-longitude=["\']([+-]?\d+(?:\.\d+)?)["\']')
_START_TIME_RE = re.compile(
    r'name=["\']start_time["\'][^>]*value=["\']([^"\']+)["\']|'
    r'value=["\']([^"\']+)["\'][^>]*name=["\']start_time["\']'
)
_ISO_TIME_RE = re.compile(r"T(\d{2}:\d{2}):\d{2}([+-]\d{2}:\d{2}|Z)?$")
_MIN_DATE_RE = re.compile(r'data-ui--calendar-min-date-value=["\'](\d{4}-\d{2}-\d{2})["\']')
_MAX_DATE_RE = re.compile(r'data-ui--calendar-max-date-value=["\'](\d{4}-\d{2}-\d{2})["\']')
_PAGE_NUM_RE = re.compile(r"restaurant_page=(\d+)")
_PREF_SELECT_RE = re.compile(r'<select[^>]*name=["\']preference_id["\'][^>]*>(.*?)</select>', re.S)
_PREF_OPTION_RE = re.compile(r'<option[^>]*value=["\']([^"\']*)["\'][^>]*>(.*?)</option>', re.S)
_DAY_ORDER = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_MEAL_WINDOWS = {
    "breakfast": (0, 11 * 60 + 30),
    "brunch": (10 * 60, 15 * 60),
    "lunch": (11 * 60, 16 * 60),
    "dinner": (16 * 60, 24 * 60),
}
_DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
}
_CACHE = DiskCache("answers")


def reserve_locale(locale: str | None) -> str:
    """Map a Tabetai locale to one of Eat App ``/reserve/``'s 12 supported languages."""
    raw = (locale or "en").strip().lower().replace("_", "-")
    return LOCALE_MAP.get(raw, LOCALE_MAP.get(raw.split("-", 1)[0], "en"))


def directory_locale(locale: str | None) -> str:
    """Map a Tabetai locale to Eat App directory prefix (``ar`` or ``en``)."""
    return "ar" if reserve_locale(locale) == "ar" else "en"


def _owns_host(host: str) -> bool:
    return host.lower() in HOSTS


def _owns_image_host(host: str) -> bool:
    low = host.lower()
    return any(low == h or low.endswith("." + h) for h in IMAGE_HOSTS)


def slug_of(value: str | None) -> str | None:
    """Extract a restaurant slug from a bare slug, path, or ``eatapp.co`` URL."""
    def _match_path(path: str):
        m = _SLUG_PATH_RE.fullmatch(path)
        if m and m.group(1) not in _RESERVED_SLUGS:
            return m
        return None

    return listing.place_id(
        value,
        bare=lambda text: bool(_SLUG_RE.fullmatch(text)) and text not in _RESERVED_SLUGS,
        path=_match_path,
        owns=_owns_host,
    )


def restaurant_url(slug: str, locale: str = "en") -> str:
    prefix = "/ar" if directory_locale(locale) == "ar" else ""
    return f"{ORIGIN_URL}{prefix}/{slug}"


def reserve_url(slug: str, locale: str = "en") -> str:
    return f"{ORIGIN_URL}/reserve/{slug}?locale={reserve_locale(locale)}"


def photo_url(value: str | None) -> str | None:
    """Normalize a relative or CDN image URL onto an allowed Eat App image host."""
    if not isinstance(value, str) or not (raw := html_lib.unescape(value).strip()):
        return None
    if raw.startswith("/"):
        raw = urljoin(ORIGIN_URL, raw)
    return listing.photo(raw, _owns_image_host)


def resolve_region(area: str | None, market: str | None = None) -> str:
    if area:
        low = area.strip().lower()
        if low in REGION_PARAMS:
            return REGION_PARAMS[low]
        for key, slug in REGION_PARAMS.items():
            if key in low:
                return slug
    if market:
        return DEFAULT_REGION_BY_MARKET.get(market.upper(), "dubai")
    return "dubai"


def resolve_cuisine(genre: str | None) -> str | None:
    if not genre:
        return None
    low = genre.strip().lower()
    if low in CUISINE_SLUGS:
        return CUISINE_SLUGS[low]
    for key in sorted(CUISINE_SLUGS, key=len, reverse=True):
        if key in low:
            return CUISINE_SLUGS[key]
    return None


def resolve_neighborhood(area: str | None) -> str | None:
    if not area:
        return None
    low = area.strip().lower()
    if low in NEIGHBORHOOD_SLUGS:
        return NEIGHBORHOOD_SLUGS[low]
    for key, slug in NEIGHBORHOOD_SLUGS.items():
        if key in low:
            return slug
    return None


def _unescape_js_string(raw: str) -> str:
    return (
        raw.replace("\\/", "/")
        .replace('\\"', '"')
        .replace("\\'", "'")
        .replace("\\n", "\n")
        .replace("\\r", "\r")
        .replace("\\t", "\t")
        .replace("\\$", "$")
    )


def _clean_text(raw: str | None) -> str:
    if not raw:
        return ""
    return " ".join(_TAG_RE.sub(" ", html_lib.unescape(raw)).split())


def _parse_price_tier(text: str | None) -> int | None:
    if not text:
        return None
    if isinstance(text, int):
        return text if 1 <= text <= 4 else None
    dollars = re.findall(r"\$+", html_lib.unescape(str(text)))
    if dollars:
        level = len(max(dollars, key=len))
        return level if 1 <= level <= 4 else None
    stripped = str(text).strip()
    if stripped.isdigit():
        val = int(stripped)
        return val if 1 <= val <= 4 else None
    return None


def _extract_js_block(html: str, pattern: re.Pattern[str]) -> str:
    match = pattern.search(html)
    return _unescape_js_string(match.group(1)) if match else ""


def parse_directory_html(html: str, *, locale: str = "en") -> tuple[list[dict[str, Any]], int]:
    """Parse ``var restaurants = "..."`` and pagination from an Eat App listing page."""
    if not html:
        return [], 1
    block = _extract_js_block(html, _JS_RESTAURANTS_RE)
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for card in block.split('class="cell large-restaurant"')[1:]:
        row = _parse_card(card, locale=locale)
        if row and row["id"] not in seen:
            seen.add(row["id"])
            rows.append(row)

    pag_block = _extract_js_block(html, _JS_PAGINATION_RE)
    pages = [int(p) for p in _PAGE_NUM_RE.findall(pag_block)]
    total_pages = max(pages) if pages else (1 if rows else 0)
    return rows, total_pages


def _parse_card(card: str, *, locale: str = "en") -> dict[str, Any] | None:
    href_m = re.search(r'<a[^>]+href=["\'](https?://eatapp\.co/[^"\'#?]+)["\']', card)
    if not href_m:
        return None
    raw_url = html_lib.unescape(href_m.group(1))
    slug = slug_of(raw_url)
    if not slug:
        return None

    name_m = re.search(r"<h3[^>]*>(.*?)</h3>", card, re.S)
    name = _clean_text(name_m.group(1)) if name_m else ""
    if not name:
        return None

    img_m = re.search(r'<img[^>]+src=["\'](https?://[^"\']+)["\'][^>]*class=["\'][^"\']*card-image', card)
    if not img_m:
        img_m = re.search(r'class=["\'][^"\']*card-image[^"\']*["\'][^>]*src=["\'](https?://[^"\']+)["\']', card)
    if not img_m:
        img_m = re.search(r'<img[^>]+src=["\'](https://ucarecdn\.com/[^"\']+)["\']', card)
    cover = photo_url(img_m.group(1)) if img_m else None

    p_raw_list = re.findall(r"<p[^>]*>(.*?)</p>", card, re.S)
    paragraphs = [_clean_text(p) for p in p_raw_list]
    area_text = paragraphs[0] if paragraphs else ""
    meta_raw = paragraphs[1] if len(paragraphs) > 1 else ""
    cuisine = ""
    dining_style = ""
    price_tier = None
    if meta_raw:
        # Format: "Italian Fine Dining • $$" or "Bar Bar • $$"
        if "•" in meta_raw:
            left, right = meta_raw.rsplit("•", 1)
            price_tier = _parse_price_tier(right)
            meta_left = left.strip()
        else:
            meta_left = meta_raw.strip()
        # Try splitting cuisine vs style using the <br> tag when present
        if len(p_raw_list) > 1 and "<br" in p_raw_list[1]:
            parts = p_raw_list[1].split("<br", 1)
            cuisine = _clean_text(parts[0])
            style_part = re.sub(r"^[^>]*>", "", parts[1])
            style_clean = _clean_text(style_part)
            if "•" in style_clean:
                style_clean = style_clean.split("•", 1)[0].strip()
            dining_style = style_clean
        else:
            cuisine = meta_left

    has_deal = bool(re.search(r">\s*(?:Deal|عرض)\s*<", card, re.I))
    rating_val = None
    for badge_m in re.finditer(r'class=["\'][^"\']*rating-block-label[^"\']*["\'][^>]*>(.*?)</span>', card, re.S):
        badge_html = badge_m.group(1)
        badge_text = _clean_text(badge_html)
        if re.search(r"deal|عرض", badge_text, re.I):
            continue
        if "star" in badge_html.lower() or re.fullmatch(r"\d\.\d", badge_text):
            score_m = re.search(r"(\d\.\d)", badge_text)
            if score_m:
                rating_val = listing.rating(score_m.group(1))
                break

    genre_parts = [g for g in (cuisine, dining_style) if g and g.lower() != cuisine.lower() or g == cuisine]
    genre = " / ".join(dict.fromkeys(p for p in genre_parts if p))
    district = _district(area_text)
    area_genre = " / ".join(part for part in (district, cuisine) if part)

    return {
        "id": slug,
        "provider": PROVIDER,
        "source": "Eat App",
        "name": name,
        "url": restaurant_url(slug, locale=locale),
        "booking_url": reserve_url(slug, locale=locale),
        "area": district,
        "address": area_text or None,
        "genre": genre,
        "cuisine": cuisine,
        "dining_style": dining_style,
        "area_genre": area_genre,
        "price_tier": price_tier,
        "price_level": "$" * price_tier if price_tier else None,
        "price_text": "$" * price_tier if price_tier else None,
        "rating": rating_val,
        "reviews": None,
        "has_deal": has_deal,
        "photo_url": cover,
        "hero_photo_urls": [cover] if cover else [],
    }


_CITY_NAMES = frozenset({"dubai", "abu dhabi", "united arab emirates", "uae"})


def _district(address: str) -> str:
    """The neighbourhood in a listed address, such as "Rixos Premium JBR - Dubai Marina - Dubai"."""
    parts = [part.strip() for part in re.split(r",|\s-\s", address)]
    parts = [part for part in parts if part and part.casefold() not in _CITY_NAMES]
    known = [part for part in parts if part.casefold() in NEIGHBORHOOD_SLUGS]
    return (known or parts or [address.strip()])[-1]


def filter_and_sort_rows(
    rows: list[dict[str, Any]],
    *,
    keyword: str | None = None,
    cuisine: str | None = None,
    area: str | None = None,
    min_price: int | None = None,
    max_price: int | None = None,
    min_rating: float | None = None,
    deals_only: bool = False,
    sort: str | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Apply client-side filtering, sorting, and limit to Eat App listing rows."""
    result = list(rows)
    if keyword:
        kw = listing.folded(keyword)
        result = [r for r in result if any(kw in listing.folded(r.get(k)) for k in ("name", "area", "cuisine", "genre", "dining_style"))]
    if cuisine:
        c = cuisine.strip().lower()
        result = [
            r for r in result
            if c in " ".join(str(r.get(k) or "") for k in ("cuisine", "genre", "dining_style")).lower()
        ]
    if area:
        a = area.strip().lower()
        if a not in ("dubai", "abu dhabi", "abu-dhabi", "杜拜", "迪拜", "دبي"):
            result = [r for r in result if a in f"{r.get('area') or ''} {r.get('address') or ''}".lower()]
    if isinstance(min_price, int) and 1 <= min_price <= 4:
        result = [r for r in result if (r.get("price_tier") or 0) >= min_price]
    if isinstance(max_price, int) and 1 <= max_price <= 4:
        result = [r for r in result if r.get("price_tier") is not None and r["price_tier"] <= max_price]
    if isinstance(min_rating, (int, float)):
        result = [r for r in result if r.get("rating") is not None and r["rating"] >= min_rating]
    if deals_only:
        result = [r for r in result if r.get("has_deal")]

    sort_key = (sort or "").strip().lower()
    if sort_key in ("rating", "rating_desc", "top_rated"):
        result.sort(key=lambda r: (r.get("rating") is None, -(r.get("rating") or 0.0), r.get("name") or ""))
    elif sort_key in ("reviews", "reviews_desc", "popular"):
        result.sort(key=lambda r: (r.get("reviews") is None, -(r.get("reviews") or 0), r.get("name") or ""))
    elif sort_key in ("price_asc", "price-asc", "price_low"):
        result.sort(key=lambda r: (r.get("price_tier") is None, r.get("price_tier") or 99, r.get("name") or ""))
    elif sort_key in ("price_desc", "price-desc", "price_high"):
        result.sort(key=lambda r: (r.get("price_tier") is None, -(r.get("price_tier") or 0), r.get("name") or ""))
    elif sort_key in ("deals", "deals_first", "deal"):
        result.sort(key=lambda r: (not bool(r.get("has_deal")), r.get("name") or ""))
    elif sort_key in ("name", "name_asc"):
        result.sort(key=lambda r: (r.get("name") or "").lower())

    if isinstance(limit, int) and limit > 0:
        result = result[:limit]
    return result


def _parse_jsonld_graph(html: str) -> dict[str, Any]:
    """Extract the richest restaurant metadata from ``<script type='application/ld+json'>``."""
    out: dict[str, Any] = {}
    for raw in _JSONLD_RE.findall(html):
        try:
            data = json.loads(raw.strip())
        except (ValueError, TypeError):
            continue
        if not isinstance(data, dict):
            continue
        nodes = data.get("@graph") if isinstance(data.get("@graph"), list) else [data]
        for node in nodes:
            if not isinstance(node, dict):
                continue
            kind = node.get("@type")
            if kind in ("FoodEstablishment", "Restaurant", "LocalBusiness"):
                if not out.get("name") and node.get("name"):
                    out["name"] = _clean_text(str(node["name"]))
                if not out.get("phone") and node.get("telephone"):
                    out["phone"] = str(node["telephone"]).strip()
                if not out.get("cuisine") and node.get("servesCuisine"):
                    out["cuisine"] = _clean_text(str(node["servesCuisine"]))
                if out.get("price_tier") is None and node.get("priceRange") is not None:
                    out["price_tier"] = _parse_price_tier(node["priceRange"])
                if not out.get("address") and isinstance(node.get("address"), dict):
                    addr = node["address"]
                    raw_parts = []
                    for key in ("streetAddress", "addressLocality", "addressRegion"):
                        val = str(addr.get(key) or "")
                        raw_parts.extend(seg.strip() for seg in val.split(","))
                    cleaned: list[str] = []
                    seen_segs: set[str] = set()
                    for p in raw_parts:
                        if not p or p == "0":
                            continue
                        norm = p.lower()
                        if not any(norm in re.split(r"\s-\s", seg) for seg in seen_segs):
                            seen_segs.add(norm)
                            cleaned.append(p)
                    out["address"] = ", ".join(cleaned)
                    out["country"] = str(addr.get("addressCountry") or "").strip().upper() or None
                if not out.get("hours") and isinstance(node.get("openingHoursSpecification"), list):
                    hours: dict[str, str] = {}
                    for spec in node["openingHoursSpecification"]:
                        if not isinstance(spec, dict):
                            continue
                        day = str(spec.get("dayOfWeek") or "").strip().lower()
                        opens = re.sub(rf"^{day}\s+", "", str(spec.get("opens") or "").strip(), flags=re.I)
                        closes = str(spec.get("closes") or "").strip()
                        if day and opens and closes:
                            hours[day] = f"{opens} - {closes}"
                    if hours:
                        out["hours"] = hours
                ar = node.get("aggregateRating")
                if isinstance(ar, dict):
                    if not out.get("description") and ar.get("description"):
                        out["description"] = _clean_text(str(ar["description"]))
                    rv = listing.rating(ar.get("ratingValue"))
                    rc = listing.count(ar.get("reviewCount"))
                    if rv is not None:
                        out["rating"] = rv
                    if rc is not None:
                        out["reviews"] = rc
                if isinstance(node.get("review"), list) and node["review"]:
                    out["reviews_recent"] = _parse_jsonld_reviews(node["review"])
            elif kind == "AggregateRating":
                if not out.get("description") and node.get("description"):
                    out["description"] = _clean_text(str(node["description"]))
                rv = listing.rating(node.get("ratingValue"))
                rc = listing.count(node.get("reviewCount"))
                if rv is not None and out.get("rating") is None:
                    out["rating"] = rv
                if rc is not None and out.get("reviews") is None:
                    out["reviews"] = rc
    return out


def _parse_jsonld_reviews(reviews: list[Any]) -> list[dict[str, Any]]:
    parsed: list[dict[str, Any]] = []
    for item in reviews[:5]:
        if not isinstance(item, dict):
            continue
        body = _clean_text(str(item.get("reviewBody") or item.get("description") or ""))
        if not body:
            continue
        rating_obj = item.get("reviewRating")
        rating_val = listing.rating(rating_obj.get("ratingValue")) if isinstance(rating_obj, dict) else None
        parsed.append({
            "title": _clean_text(str(item.get("name") or "")),
            "excerpt": body,
            "rating": rating_val,
        })
    return parsed


def _parse_gallery_photos(html: str) -> list[str]:
    """Collect deduplicated full-size shop gallery photos (skipping small thumbnails)."""
    photos: list[str] = []
    seen: set[str] = set()

    def _add(raw: str | None) -> None:
        normalized = photo_url(raw)
        if not normalized:
            return
        # Drop small thumbnails like height=100 or 200x116
        if re.search(r"height=(?:100|116)\b|scale_crop/200x", normalized):
            return
        base_key = normalized.split("?", 1)[0]
        if base_key in seen:
            return
        seen.add(base_key)
        photos.append(normalized)

    # Prefer Eat App's hosted full-size restaurant gallery images first
    for m in re.finditer(
        r'https://eatapp\.co/[a-z0-9-]+/images/[a-z0-9._-]+\.(?:jpg|jpeg|png|webp)\?height=500[^"\'\s<>)]*',
        html,
        re.I,
    ):
        _add(m.group(0))
    # Then Uploadcare hero/cover images (870x500)
    for m in re.finditer(
        r'https://ucarecdn\.com/[0-9a-f-]+/-/scale_crop/870x500/',
        html,
        re.I,
    ):
        _add(m.group(0))
    # Fallback to og:image
    og_m = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']', html)
    if og_m:
        _add(og_m.group(1))
    return photos


def _parse_menus(html: str) -> list[dict[str, Any]]:
    """Extract menu items/links from the ``<h2>Menu</h2>`` section."""
    heading = re.search(r"<h2[^>]*>\s*Menu\s*</h2>",html,re.I)
    if not heading: return []
    idx=heading.start()
    end = html.find("<!-- Experiences -->", heading.end())
    if end == -1:
        end = html.find("<h2", heading.end())
    section = html[idx:end if end != -1 else len(html)]
    menus: list[dict[str, Any]] = []
    seen: set[str] = set()
    for block in section.split('class="cell medium-card"')[1:]:
        link_m = re.search(r'<a[^>]+href=["\'](https?://[^"\']+)["\']', block)
        title_m = re.search(r"<h3[^>]*>(.*?)</h3>", block, re.S)
        sub_m = re.search(r"<p[^>]*>(.*?)</p>", block, re.S)
        img_m = re.search(r'<img[^>]+src=["\'](https?://[^"\']+)["\']', block)
        url = html_lib.unescape(link_m.group(1)) if link_m else None
        title = _clean_text(title_m.group(1)) if title_m else "Menu"
        if not url or url in seen:
            continue
        seen.add(url)
        item: dict[str, Any] = {
            "name": title,
            "url": url,
            "description": _clean_text(sub_m.group(1)) if sub_m else "",
            "menu_description": _clean_text(sub_m.group(1)) if sub_m else "",
        }
        if img_m and (pic := photo_url(img_m.group(1))):
            item["photo_url"] = pic
        menus.append(item)
    return menus


def _parse_experiences(html: str) -> list[dict[str, Any]]:
    """Extract special dining experiences/offers from ``<h2>Experiences</h2>``."""
    idx = html.find("<!-- Experiences -->")
    if idx == -1:
        return []
    end = html.find("<!-- Location -->", idx)
    if end == -1:
        end = html.find("<h2>Location</h2>", idx)
    section = html[idx:end if end != -1 else idx + 6000]
    offers: list[dict[str, Any]] = []
    seen: set[str] = set()
    for block in section.split('class="experience-card-container')[1:]:
        link_m = re.search(r'<a[^>]+href=["\'](https?://eatapp\.co/[^"\']+)["\']', block)
        title_m = re.search(r"<h3[^>]*>(.*?)</h3>", block, re.S)
        title = _clean_text(title_m.group(1)) if title_m else ""
        url = html_lib.unescape(link_m.group(1)) if link_m else None
        if not title or (url and url in seen):
            continue
        if url:
            seen.add(url)
        offers.append({"name": title, "url": url})
    return offers


def _format_hours(hours_map: dict[str, str] | None) -> str:
    """Format a weekday hours dict as a human-readable string for ``week_hours``."""
    if not hours_map:
        return ""
    ordered = [d for d in _DAY_ORDER if d in hours_map] + [d for d in hours_map if d not in _DAY_ORDER]
    return "\n".join(f"{day.capitalize()}: {hours_map[day]}" for day in ordered)


def parse_detail_html(html: str, slug: str, *, locale: str = "en") -> dict[str, Any]:
    """Parse an Eat App restaurant detail page into normalized Tabetai fields."""
    ld = _parse_jsonld_graph(html)
    h1_m = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.S)
    name = ld.get("name") or (_clean_text(h1_m.group(1)) if h1_m else slug)
    photos = _parse_gallery_photos(html)
    menus = _parse_menus(html)
    experiences = _parse_experiences(html)

    lat_m = _DATA_LAT_RE.search(html)
    lng_m = _DATA_LNG_RE.search(html)
    geo = listing.point(lat_m.group(1) if lat_m else None, lng_m.group(1) if lng_m else None)

    price_tier = ld.get("price_tier")
    hours_map = ld.get("hours") or {}
    return {
        "id": slug,
        "provider": PROVIDER,
        "source": "Eat App",
        "name": name,
        "url": restaurant_url(slug, locale=locale),
        "booking_url": reserve_url(slug, locale=locale),
        "description": ld.get("description") or "",
        "address": ld.get("address") or "",
        "country": ld.get("country"),
        "phone": ld.get("phone"),
        "telephone": ld.get("phone"),
        "cuisine": ld.get("cuisine") or "",
        "genre": ld.get("cuisine") or "",
        "price_tier": price_tier,
        "price_level": "$" * price_tier if price_tier else None,
        "price_text": "$" * price_tier if price_tier else None,
        "rating": ld.get("rating"),
        "reviews": ld.get("reviews"),
        "reviews_recent": ld.get("reviews_recent") or [],
        "hours" if len(hours_map) == 7 else "some_hours": _format_hours(hours_map),
        "hours_by_day": hours_map,
        "geo": geo,
        "photo_url": photos[0] if photos else None,
        "hero_photo_urls": photos,
        "menu": [],
        "dishes": [],
        "menu_links": [{"url":m["url"],"label":m["name"],"description":m.get("description")} for m in menus],
        "menu_files": [m["url"] for m in menus if urlsplit(m["url"]).hostname=="ucarecdn.com" or urlsplit(m["url"]).path.lower().endswith((".pdf",".jpg",".jpeg",".png",".webp"))],
        "menu_url": menus[0]["url"] if menus else None,
        "menu_status": "link_only" if menus else "unavailable",
        "menu_scope": "menu_link" if menus else "unavailable",
        "experiences": experiences,
    }


def _minutes_of(hhmm: str) -> int:
    hh, mm = hhmm.split(":", 1)
    return int(hh) * 60 + int(mm)


def parse_availability_html(
    html: str,
    *,
    date: str,
    people: int,
    meal: str | None = None,
    locale: str = "en",
    timezone: str = "Asia/Dubai",
) -> dict[str, Any]:
    """Parse live availability slots and calendar bounds from ``/reserve/<slug>`` HTML."""
    min_m = _MIN_DATE_RE.search(html)
    max_m = _MAX_DATE_RE.search(html)
    min_date = min_m.group(1) if min_m else None
    max_date = max_m.group(1) if max_m else None

    slot_times: list[str] = []
    slots: list[str] = []
    seen: set[str] = set()
    detected_tz = timezone
    listed = False
    for m in _START_TIME_RE.finditer(html):
        listed = True
        tag = re.sub(r"""data-[\w-]+=("[^"]*"|'[^']*')""", "", html[html.rfind("<", 0, m.start()):html.find(">", m.end())])
        if re.search(r"\sdisabled\b", tag):
            continue  # shown, but taken or not on sale
        iso = (m.group(1) or m.group(2) or "").strip()
        tm = _ISO_TIME_RE.search(iso)
        if not tm:
            continue
        hhmm = tm.group(1)
        if hhmm in seen:
            continue
        seen.add(hhmm)
        slots.append(hhmm)
        slot_times.append(iso)

    slots.sort()
    slot_times.sort()
    if meal and (window := _MEAL_WINDOWS.get(meal.strip().lower())):
        lo, hi = window
        slots = [s for s in slots if lo <= _minutes_of(s) < hi]
        slot_times = [
            iso for iso in slot_times
            if (tm := _ISO_TIME_RE.search(iso)) and lo <= _minutes_of(tm.group(1)) < hi
        ]

    # Validate timezone string using zoneinfo when possible.
    try:
        ZoneInfo(detected_tz)
    except Exception:
        detected_tz = "Asia/Dubai"

    preferences: list[dict[str, str]] = []
    pref_m = _PREF_SELECT_RE.search(html)
    if pref_m:
        for val, label in _PREF_OPTION_RE.findall(pref_m.group(1)):
            clean_val = val.strip()
            clean_label = _clean_text(label)
            if clean_val and clean_label:
                preferences.append({"id": clean_val, "name": clean_label})

    out_of_range = bool((min_date and date < min_date) or (max_date and date > max_date))
    status = "outside_range" if out_of_range else ("available" if slots else "full")

    return {
        "status": status,
        "available": bool(slots) and not out_of_range,
        "date": date,
        "people": people,
        "meal": meal,
        "slots": slots,
        "slot_times": slot_times,
        "slot_count": len(slots),
        "times_listed": listed,
        "preferences": preferences,
        "min_date": min_date,
        "max_date": max_date,
        "timezone": detected_tz,
        "locale": reserve_locale(locale),
        "languages": list(SUPPORTED_RESERVE_LOCALES),
    }


_CHALLENGE_MARKERS = ("just a moment", "cf-browser-verification", "attention required! | cloudflare")


def _check_response(text: str, url: str) -> str:
    low = text[:4096].lower()
    if any(marker in low for marker in _CHALLENGE_MARKERS):
        web.limited(PROVIDER)
        raise reading.status_error(url, 429, "Eat App asks to confirm the visitor")
    return text


class EatAppClient:
    """Pure-HTTP client for Eat App using ``providers.transport.web.page``."""

    def __init__(self, opener: Opener | None = None, *, cache: DiskCache | None = _CACHE):
        self._opener = opener
        self._cache = cache

    def _get_text(self, url: str, *, ttl: int | None = None, locale: str = "en") -> str:
        loc = reserve_locale(locale)
        accept_lang = "en-US,en;q=0.9" if loc == "en" else f"{loc},en;q=0.8"
        headers = {**_DEFAULT_HEADERS, "Accept-Language": accept_lang}

        def _fetch() -> str:
            if self._opener is not None:
                req = urllib.request.Request(url, headers=headers)
                text = reading.send(req, 25.0, self._opener, "Eat App", 8_000_000).decode("utf-8", errors="replace")
            else:
                text = web.page(url, headers=headers, cache=False, provider=PROVIDER)
            return _check_response(text, url)

        if ttl is None or self._cache is None:
            return _fetch()
        cache_key = f"{PROVIDER}:{url}:{loc}"
        with web.one_reader(cache_key):
            cached = self._cache.read(cache_key)
            if cached is not None:
                return cached[0]
            fresh = _fetch()
            self._cache.write(cache_key, fresh, ttl)
            return fresh

    def fetch_search(
        self,
        *,
        region: str = "dubai",
        keyword: str | None = None,
        page: int = 1,
        locale: str = "en",
    ) -> str:
        prefix = "/ar" if directory_locale(locale) == "ar" else ""
        params: list[tuple[str, str]] = [("only_restaurants", "true")]
        if keyword:
            params.append(("q[search_cont]", re.split(r"['’]", keyword.strip())[0]))  # "Roberto" finds Roberto's and Robertos
        if page > 1:
            params.append(("restaurant_page", str(page)))
        url = f"{ORIGIN_URL}{prefix}/{region}/search?{urlencode(params)}"
        return self._get_text(url, ttl=reading.LIST_S, locale=locale)

    def fetch_category(
        self,
        *,
        region: str = "dubai",
        slug: str,
        page: int = 1,
        locale: str = "en",
    ) -> str:
        prefix = "/ar" if directory_locale(locale) == "ar" else ""
        query = f"?{urlencode([('restaurant_page', str(page))])}" if page > 1 else ""
        url = f"{ORIGIN_URL}{prefix}/{region}/{slug}-restaurants{query}"
        return self._get_text(url, ttl=reading.LIST_S, locale=locale)

    def fetch_detail(self, slug: str, *, locale: str = "en") -> str:
        return self._get_text(restaurant_url(slug, locale=locale), ttl=reading.PAGE_S, locale=locale)

    def fetch_availability(
        self,
        slug: str,
        *,
        date: str,
        people: int = 2,
        locale: str = "en",
    ) -> str:
        # Availability is strictly live-only: never cached.
        params = urlencode({
            "covers": str(int(people)),
            "date": date,
            "locale": reserve_locale(locale),
        })
        url = f"{ORIGIN_URL}/reserve/{slug}?{params}"
        return self._get_text(url, ttl=None, locale=locale)

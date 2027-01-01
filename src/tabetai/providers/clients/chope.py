"""Read public Chope restaurant listings, details, menus, and seat availability over pure HTTP.

Chope serves signed-out HTTP endpoints on ``https://www.chope.co``:
- ``GET /{city}-restaurants/category/get_merchant_result``: JSON envelope
  wrapping rendered restaurant cards (``content``, ``page``, ``loadmore``),
  with server-side sorting (``order``: 9 relevance, 1 popularity, 2 distance,
  4 price low-to-high, 8 rating high-to-low) and filters (``cuids``, ``loids``,
  ``ops``, ``restaurant_type``, ``date``, ``time``, ``adults``, ``children``).
- ``GET /{city}-restaurants/restaurant/{slug}``: detail page HTML containing
  JSON-LD ``Restaurant`` metadata (rating, review count, reviews, address, geo,
  telephone, priceRange), gallery photos, menu PDFs, Menu Highlights, operating
  hours, and the booking ``rid``.
- ``POST /{city}-restaurants/categories/get_times``: available time slots as
  ``<option reservation_charge="..." value="7:00 pm">`` elements.
- ``POST /{city}-restaurants/categories/get_availability_section``: available
  seating sections (Counter Seats, Dining Table, etc.) for a chosen slot.

It never submits, edits, or cancels reservations.
"""

from __future__ import annotations

from functools import lru_cache
import html as html_lib
import json
import re
import urllib.request
from datetime import datetime
from typing import Any, Callable
from urllib.parse import urlencode, urlparse

from tabetai.domain.market_food import bundled_query_aliases
from tabetai.domain.market_places import PLACES, aliases
from tabetai.providers.clients import listing
from tabetai.providers.transport.reading import reader, send

WEB_BASE = "https://www.chope.co"
BOOK_BASE = "https://book.chope.co"
STATIC_HOST = "static.chope.co"
_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_MAX_BODY = 8 * 1024 * 1024
_HOSTS = frozenset({"chope.co", "www.chope.co", "book.chope.co", "booking.chope.co"})
_PHOTO_HOSTS = frozenset({"static.chope.co"})
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,160}$", re.I)
_PATH_RESTAURANT_RE = re.compile(
    r"/([a-z-]+-restaurants)/restaurant/([a-z0-9][a-z0-9_-]{1,160})(?:/|$|\?)",
    re.I,
)
_RID_RE = re.compile(r"^[a-z0-9-]{8,80}$", re.I)

SUPPORTED_MARKETS = ("SG", "TH", "ID", "CN")

CITY_BY_MARKET: dict[str, str] = {
    "SG": "singapore",
    "TH": "bangkok",
    "ID": "jakarta",
    "CN": "shanghai",
}

_MARKET_BY_CITY: dict[str, str] = {
    "singapore": "SG",
    "bangkok": "TH",
    "phuket": "TH",
    "jakarta": "ID",
    "bali": "ID",
    "shanghai": "CN",
    "beijing": "CN",
}

_CITY_ALIASES: list[tuple[str, str]] = [
    ("singapore", "singapore"),
    ("新加坡", "singapore"),
    ("bangkok", "bangkok"),
    ("曼谷", "bangkok"),
    ("phuket", "phuket"),
    ("普吉", "phuket"),
    ("布吉", "phuket"),
    ("jakarta", "jakarta"),
    ("雅加達", "jakarta"),
    ("雅加达", "jakarta"),
    ("bali", "bali"),
    ("峇里", "bali"),
    ("巴厘", "bali"),
    ("shanghai", "shanghai"),
    ("上海", "shanghai"),
    ("beijing", "beijing"),
    ("北京", "beijing"),
]

# Verified against https://www.chope.co/singapore-restaurants/category/restaurant/2 on 2026-12-30.
_SORTS: dict[str, int] = {
    "relevance": 9,
    "popular": 1,
    "popularity": 1,
    "most_popular": 1,
    "reviews": 1,
    "review_count": 1,
    "distance": 2,
    "price_low": 4,
    "price_asc": 4,
    "cheapest": 4,
    "rating": 8,
    "highest_rated": 8,
    "highest_rating": 8,
    "score": 8,
}

# Verified quick_filters_type="CUISINE" option IDs per city on 2026-12-30.
CUISINE_IDS_BY_CITY: dict[str, dict[str, str]] = {
    "singapore": {
        "asian": "12065",
        "australian": "28",
        "american": "6",
        "breakfast": "130",
        "all-day breakfast": "130",
        "bbq": "1555",
        "bar": "8",
        "british": "136",
        "buffet": "13",
        "burgers": "1315",
        "cafe": "521",
        "chinese": "15",
        "coffee": "12075",
        "desserts": "12064",
        "dim sum": "168",
        "french": "23",
        "fusion": "30",
        "german": "158",
        "greek": "139",
        "halal": "309",
        "indian": "18",
        "italian": "24",
        "japanese": "16",
        "korean": "17",
        "mexican": "304",
        "omakase": "12073",
        "seafood": "40",
        "spanish": "26",
        "steakhouse": "42",
        "steak": "42",
        "thai": "21",
        "vietnamese": "22",
        "western": "12072",
    },
    "bangkok": {
        "bar": "1350",
        "buffet": "1356",
        "cafe": "1357",
        "chinese": "1365",
        "indonesian": "1378",
        "italian": "1380",
        "japanese": "1381",
        "steakhouse": "1340",
        "steak": "1340",
        "thai": "1337",
    },
    "phuket": {
        "bar": "1548",
        "buffet": "1213",
        "cafe": "12431",
        "chinese": "1214",
        "indonesian": "1551",
        "italian": "1198",
        "japanese": "1201",
        "seafood": "1206",
        "steakhouse": "1260",
        "steak": "1260",
        "thai": "1197",
    },
    "jakarta": {
        "bar": "1706",
        "buffet": "1095",
        "cafe": "1981",
        "chinese": "816",
        "indonesian": "819",
        "italian": "827",
        "japanese": "821",
        "seafood": "834",
        "thai": "829",
    },
    "bali": {
        "chinese": "895",
        "indonesian": "898",
        "italian": "906",
        "japanese": "900",
        "seafood": "913",
        "thai": "908",
    },
    "shanghai": {
        "bar": "382",
        "buffet": "389",
        "chinese": "390",
        "indonesian": "1042",
        "italian": "398",
        "japanese": "399",
        "seafood": "405",
        "steakhouse": "702",
        "steak": "702",
        "thai": "1039",
    },
}

SG_CUISINE_IDS = CUISINE_IDS_BY_CITY["singapore"]

# Verified quick_filters_type="LOCATION" option IDs (common districts) per city on 2026-12-30.
LOCATION_IDS_BY_CITY: dict[str, dict[str, str]] = {
    "singapore": {
        "bukit timah": "101",
        "武吉知馬": "101",
        "buona vista": "313",
        "changi": "137",
        "樟宜": "137",
        "chinatown": "105",
        "牛車水": "105",
        "牛车水": "105",
        "city hall": "106",
        "市政廳": "106",
        "clarke quay": "128",
        "克拉碼頭": "128",
        "克拉码头": "128",
        "club street": "314",
        "dempsey": "11",
        "登普西": "11",
        "dhoby ghaut": "118",
        "多美歌": "118",
        "duxton": "131",
        "east coast": "143",
        "東海岸": "143",
        "farrer park": "12535",
        "fullerton": "107",
        "geylang": "12520",
        "芽籠": "12520",
        "harbourfront": "113",
        "港灣": "113",
        "holland village": "102",
        "荷蘭村": "102",
        "jalan besar": "684",
        "joo chiat": "12539",
        "如切": "12539",
        "jurong east": "12521",
        "裕廊東": "12521",
        "kallang": "517",
        "加冷": "517",
        "kampong glam": "12537",
        "甘榜格南": "12537",
        "katong": "12538",
        "加東": "12538",
        "keong saik": "316",
        "恭錫": "316",
        "lavender": "735",
        "little india": "115",
        "小印度": "115",
        "marina bay": "108",
        "濱海灣": "108",
        "滨海湾": "108",
        "marina central": "1936",
        "marine parade": "492",
        "newton": "119",
        "紐頓": "119",
        "novena": "140",
        "諾維娜": "140",
        "orchard": "120",
        "烏節": "120",
        "烏節路": "120",
        "乌节": "120",
        "乌节路": "120",
        "outram": "1030",
        "歐南園": "1030",
        "paya lebar": "507",
        "巴耶利峇": "507",
        "promenade": "315",
        "punggol": "556",
        "榜鵝": "556",
        "raffles place": "110",
        "萊佛士": "110",
        "river valley": "123",
        "里峇峇利": "123",
        "robertson quay": "124",
        "羅伯遜碼頭": "124",
        "sentosa": "117",
        "聖淘沙": "117",
        "圣淘沙": "117",
        "serangoon": "161",
        "實龍崗": "161",
        "siglap": "12528",
        "somerset": "12524",
        "索美塞": "12524",
        "tampines": "141",
        "淡濱尼": "141",
        "tanglin": "121",
        "東陵": "121",
        "tanjong pagar": "111",
        "丹戎巴葛": "111",
        "telok ayer": "1524",
        "直落亞逸": "1524",
        "tiong bahru": "132",
        "中峇魯": "132",
        "toa payoh": "321",
        "大巴窯": "321",
        "west coast": "656",
        "西海岸": "656",
        "boat quay": "104",
        "駁船碼頭": "104",
        "bugis": "127",
        "武吉士": "127",
    },
    "bangkok": {
        "ari": "1427",
        "阿里": "1427",
        "asoke": "677",
        "asok": "677",
        "阿索克": "677",
        "bang rak": "12573",
        "banthatthong": "12566",
        "charoen krung": "634",
        "charoen nakorn": "711",
        "chatuchak": "1108",
        "恰圖恰": "1108",
        "china town": "1651",
        "chinatown": "1651",
        "唐人街": "1651",
        "chit lom": "1590",
        "chidlom": "1590",
        "奇隆": "1590",
        "ekkamai": "661",
        "ekamai": "661",
        "伊卡邁": "661",
        "huai khwang": "1269",
        "langsuan": "645",
        "lumpini": "667",
        "倫披尼": "667",
        "nana": "678",
        "娜娜": "678",
        "on nut": "12052",
        "pathum wan": "647",
        "phra khanong": "12030",
        "phrom phong": "650",
        "澎蓬": "650",
        "ploenchit": "635",
        "奔集": "635",
        "rama 4": "1270",
        "rama 9": "1713",
        "ratchadamri": "643",
        "ratchaprasong": "653",
        "ratchathewi": "12567",
        "riverside": "720",
        "昭披耶河": "720",
        "河濱": "720",
        "sala daeng": "1666",
        "莎拉當": "1666",
        "sathorn": "646",
        "沙吞": "646",
        "siam": "615",
        "暹羅": "615",
        "暹罗": "615",
        "silom": "633",
        "是隆": "633",
        "sukhumvit": "636",
        "素坤逸": "636",
        "surawong": "1488",
        "thong lo": "642",
        "thonglor": "642",
        "通羅": "642",
        "通罗": "642",
        "upper sukhumvit": "637",
        "watthana": "12438",
        "yen akat": "12018",
    },
}

# Verified quick_filters_type="PRICE" option IDs per city on 2026-12-30.
PRICE_OPS_BY_CITY: dict[str, dict[str, str]] = {
    "singapore": {"$$": "79", "$$$": "80", "$$$$": "87", "$$$$$": "86"},
    "bangkok": {"$$": "638", "$$$": "639", "$$$$": "640", "$$$$$": "641"},
    "jakarta": {"$$": "1212", "$$$": "1143", "$$$$": "1144", "$$$$$": "1145"},
    "bali": {"$$": "1130", "$$$": "1131", "$$$$": "1132", "$$$$$": "1133"},
}

SG_PRICE_OPS = PRICE_OPS_BY_CITY["singapore"]

SG_SERVICE_OPS: dict[str, str] = {
    "reservation": "12040",
    "deals": "12043",
}

SG_MICHELIN_OPS: dict[str, str] = {
    "3 stars": "1842",
    "2 stars": "1101",
    "1 star": "1103",
    "bib gourmand": "1104",
}

@lru_cache(maxsize=1)
def _cuisine_aliases():
    return {
        **bundled_query_aliases("SG"),
        **bundled_query_aliases("TH"),
        "sushi": "sushi",
        "壽司": "sushi",
        "寿司": "sushi",
        "ramen": "ramen",
        "拉麵": "ramen",
        "omakase": "omakase",
        "無菜單": "omakase",
        "buffet": "buffet",
        "自助餐": "buffet",
        "吃到飽": "buffet",
        "dim sum": "dim sum",
        "點心": "dim sum",
        "飲茶": "dim sum",
        "steak": "steakhouse",
        "steakhouse": "steakhouse",
        "牛排": "steakhouse",
        "seafood": "seafood",
        "海鮮": "seafood",
        "japanese": "japanese",
        "日式": "japanese",
        "日本料理": "japanese",
        "chinese": "chinese",
        "中菜": "chinese",
        "thai": "thai",
        "泰式": "thai",
        "泰國菜": "thai",
        "italian": "italian",
        "義大利": "italian",
        "french": "french",
        "法式": "french",
        "korean": "korean",
        "韓式": "korean",
        "indian": "indian",
        "印度": "indian",
        "vietnamese": "vietnamese",
        "越南": "vietnamese",
        "spanish": "spanish",
        "西班牙": "spanish",
        "mexican": "mexican",
        "墨西哥": "mexican",
        "cafe": "cafe",
        "咖啡": "cafe",
        "bbq": "bbq",
        "燒烤": "bbq",
        "bar": "bar",
        "酒吧": "bar",
        "western": "western",
        "西餐": "western",
        "fusion": "fusion",
    }

_CITY_KEYS: dict[str, frozenset[str]] = {
    "SG": frozenset({"singapore"}),
    "TH": frozenset({"bangkok", "phuket", "thailand"}),
}

_DISTRICT_ALIASES: dict[str, dict[str, str]] = {
    market: {
        token: PLACES[market][key][0]
        for key in PLACES[market]
        if key not in _CITY_KEYS.get(market, frozenset())
        for token in aliases(market, [key])
    }
    for market in ("SG", "TH")
    if market in PLACES
}

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_CARD_START_RE = re.compile(r'<li[^>]*class=["\']card_container\b', re.I)
_LD_JSON_RE = re.compile(
    r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.S | re.I,
)
_OPTION_RE = re.compile(r"<option\b([^>]*)>(.*?)</option>", re.S | re.I)
_ATTR_RE = re.compile(r"""([a-zA-Z_:][a-zA-Z0-9_.:-]*)\s*=\s*(?:"([^"]*)"|'([^']*)')""")


def _strip_tags(fragment: str | None) -> str:
    if not fragment:
        return ""
    return _WS_RE.sub(" ", html_lib.unescape(_TAG_RE.sub(" ", fragment))).strip()


def _parse_attrs(attr_str: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in _ATTR_RE.finditer(attr_str):
        out[m.group(1).lower()] = html_lib.unescape(m.group(2) if m.group(2) is not None else m.group(3))
    return out


def is_chope_host(host: str | None) -> bool:
    return bool(host) and host.lower() in _HOSTS


def resolve_city(market: str | None, area: str | None = None) -> str | None:
    """Return the Chope city path prefix (e.g. ``'singapore'``, ``'bangkok'``)."""
    text = (area or "").strip()
    if text:
        lowered = text.casefold()
        for token, city in _CITY_ALIASES:
            if token.isascii():
                if re.search(rf"\b{re.escape(token)}\b", lowered):
                    return city
            elif token in text:
                return city
    code = (market or "").strip().upper()
    for home, key in (("TH", "bangkok"), ("ID", "jakarta"), ("ID", "bali")):
        if code == home and listing.in_city(home, key, text):
            return key
    return None if code in ("TH", "ID") else CITY_BY_MARKET.get(code)


# Chope lists the whole island together and writes the district as the address.
_BALI_DISTRICTS = {
    "Ubud": ("ubud", "烏布", "乌布"), "Seminyak": ("seminyak", "水明漾"), "Canggu": ("canggu", "長谷", "倉古"),
    "Kuta": ("kuta", "庫塔", "库塔"), "Sanur": ("sanur", "沙努爾"), "Uluwatu": ("uluwatu", "烏魯瓦圖"),
    "Jimbaran": ("jimbaran", "金巴蘭"), "Nusa Dua": ("nusa dua", "努沙杜瓦"), "Legian": ("legian",), "Denpasar": ("denpasar", "登巴薩"),
}


def bali_district(city: str | None, area: str | None) -> str | None:
    """The district an area names in Bali, as Chope writes it."""
    if city != "bali":
        return None
    return next((name for name, words in _BALI_DISTRICTS.items() if any(listing.contains(area or "", word) for word in words)), None)


def market_of_city(city: str | None) -> str | None:
    return _MARKET_BY_CITY.get((city or "").strip().lower())


def parse_url(value: str | None) -> tuple[str | None, str | None]:
    """Return ``(city_slug, restaurant_slug)`` from a Chope restaurant URL or path."""
    if not value or not isinstance(value, str):
        return None, None
    raw = value.strip()
    if not raw:
        return None, None
    if raw.startswith("http://") or raw.startswith("https://"):
        parsed = urlparse(raw)
        if not is_chope_host(parsed.hostname):
            return None, None
        path = parsed.path
    else:
        path = raw
    m = _PATH_RESTAURANT_RE.search(path)
    if m:
        city_part = m.group(1).lower()
        city = city_part.removesuffix("-restaurants")
        return city, m.group(2)
    return None, None


def restaurant_id(value: str | None) -> str | None:
    """Return the Chope restaurant slug (or bare slug/rid) from ``value``."""
    city, slug = parse_url(value)
    if slug:
        return slug
    if not value or not isinstance(value, str):
        return None
    raw = value.strip()
    if "://" in raw or "/" in raw:
        return None
    if _SLUG_RE.fullmatch(raw) and ("-" in raw or len(raw) >= 3):
        return raw
    return None


# Verified against live Chope pages and static lang JS files on 2026-12-30.
# Chope has no zh_TW/ja_JP bundle; those default to en_US.
_LANG_CODES: dict[str, str] = {
    "en": "en_US",
    "en-us": "en_US",
    "en_us": "en_US",
    "th": "th_TH",
    "th-th": "th_TH",
    "th_th": "th_TH",
    "id": "id_ID",
    "id-id": "id_ID",
    "id_id": "id_ID",
    "cn": "zh_CN",
    "zh": "zh_CN",
    "zh-cn": "zh_CN",
    "zh_cn": "zh_CN",
}

_ACCEPT_LANG: dict[str, str] = {
    "en_US": "en-US,en;q=0.9",
    "th_TH": "th-TH,th;q=0.9,en;q=0.8",
    "id_ID": "id-ID,id;q=0.9,en;q=0.8",
    "zh_CN": "zh-CN,zh;q=0.9,en;q=0.8",
}


def lang_code(locale: str | None) -> str:
    """Map a Tabetai locale to a live Chope ``lang`` query parameter."""
    key = (locale or "en").strip().lower()
    return _LANG_CODES.get(key, "en_US")


def accept_language(locale: str | None) -> str:
    return _ACCEPT_LANG.get(lang_code(locale), "en-US,en;q=0.9")


def restaurant_url(slug: str | None, city: str = "singapore", locale: str | None = None) -> str | None:
    """Return the canonical HTTPS Chope restaurant URL."""
    ident = restaurant_id(slug) if slug else None
    if not ident:
        return None
    city_slug = (city or "singapore").strip().lower().removesuffix("-restaurants")
    url = f"{WEB_BASE}/{city_slug}-restaurants/restaurant/{ident}"
    code = lang_code(locale)
    return f"{url}?lang={code}" if locale and code != "en_US" else url


def booking_url(rid: str | None) -> str | None:
    """Return the direct Chope booking page URL for a ``rid``."""
    if not rid or not isinstance(rid, str):
        return None
    cleaned = rid.strip()
    if not _RID_RE.fullmatch(cleaned):
        return None
    return f"{BOOK_BASE}/booking?rid={cleaned}"


def booking_rid_from_url(value: str | None) -> str | None:
    """Extract the ``rid`` query parameter from a ``book.chope.co/booking?rid=...`` URL."""
    if not value or not isinstance(value, str):
        return None
    raw = value.strip()
    if not (raw.startswith("http://") or raw.startswith("https://")):
        return None
    parsed = urlparse(raw)
    if not is_chope_host(parsed.hostname):
        return None
    m = re.search(r"(?:^|&)rid=([a-zA-Z0-9-]{8,80})(?:&|$)", parsed.query)
    return m.group(1) if m else None


# Chope writes the hours of a page in the clock of the city in its address, whatever restaurant is asked for.
_CLOCK_CITIES = {"bkk": "bangkok", "vn": "bangkok", "jkt": "jakarta", "bali": "bali", "my": "singapore", "sg": "singapore"}


def clock_city(rid: str | None) -> str | None:
    """The city whose clock a booking id asks for, by the country at its end. Older ids do not have one."""
    found = re.search(r"\d{4}(bkk|vn|jkt|bali|my|sg)$", rid or "", re.I)
    return _CLOCK_CITIES[found.group(1).lower()] if found else None


def sort_code(sort: str | None) -> int | None:
    return _SORTS.get((sort or "").strip().lower())


def cuisine_query(name: str | None) -> str:
    return listing.alias(name, _cuisine_aliases())


def search_queries(text: str | None) -> list[str]:
    return listing.with_alias(text, _cuisine_aliases())


def cuisine_id(city: str | None, name: str | None) -> str | None:
    """Return a verified Chope ``cuids`` id for ``city`` when available."""
    if not name:
        return None
    city_slug = (city or "").strip().lower().removesuffix("-restaurants")
    table = CUISINE_IDS_BY_CITY.get(city_slug)
    if not table:
        return None
    canonical = cuisine_query(name).strip().lower()
    return table.get(canonical) or table.get(name.strip().lower())


def location_id(city: str | None, area: str | None) -> str | None:
    """Return a verified Chope ``loids`` id for ``area`` inside ``city`` when available."""
    if not area:
        return None
    city_slug = (city or "").strip().lower().removesuffix("-restaurants")
    table = LOCATION_IDS_BY_CITY.get(city_slug)
    if not table:
        return None
    raw = area.strip()
    lowered = raw.casefold()
    matched = [
        (len(token), oid)
        for token, oid in table.items()
        if (re.search(rf"\b{re.escape(token)}\b", lowered) if token.isascii() else token in raw)
    ]
    return max(matched)[1] if matched else None


def district_query(market: str | None, area: str | None) -> str | None:
    """Return the English sub-district name for ``area`` when narrower than the city."""
    code = (market or "").strip().upper()
    text = (area or "").strip()
    table = _DISTRICT_ALIASES.get(code)
    if not text or not table:
        return None
    matched = [
        (len(token), name)
        for token, name in table.items()
        if listing.contains(text, token)
    ]
    return max(matched)[1] if matched else None


def photo_url(value: Any) -> str | None:
    """Resolve a Chope static image URL to HTTPS on ``static.chope.co``."""
    if not isinstance(value, str):
        return None
    raw = html_lib.unescape(value.strip())
    if not raw or "zw.png" in raw or "badge.png" in raw or "placeholder" in raw:
        return None
    if raw.startswith("//"):
        raw = f"https:{raw}"
    return listing.photo(raw, lambda host: host in _PHOTO_HOSTS)


def parse_rating(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return round(float(value), 2) if 0 < float(value) <= 5.0 else None
    if isinstance(value, str):
        text = value.strip()
        try:
            score = float(text)
        except ValueError:
            return None
        return round(score, 2) if 0 < score <= 5.0 else None
    return None


def parse_time_label(label: str | None) -> str | None:
    """Convert Chope time labels like ``'7:00 pm'`` or ``'11:30 am'`` to ``'HH:MM'``."""
    if not label or not isinstance(label, str):
        return None
    text = _WS_RE.sub(" ", label.strip()).lower()
    for fmt in ("%I:%M %p", "%I:%M%p", "%H:%M"):
        try:
            return datetime.strptime(text, fmt).strftime("%H:%M")
        except ValueError:
            continue
    return None


def parse_times_html(options_html: str | None) -> list[dict[str, Any]]:
    """Parse Chope ``get_times`` ``<option>`` HTML into structured time slots."""
    if not options_html or not isinstance(options_html, str):
        return []
    slots: list[dict[str, Any]] = []
    seen: set[str] = set()
    for match in _OPTION_RE.finditer(options_html):
        attrs = _parse_attrs(match.group(1))
        raw_val = attrs.get("value") or _strip_tags(match.group(2))
        if not raw_val or "select" in raw_val.lower() or "no " in raw_val.lower():
            continue
        hhmm = parse_time_label(raw_val)
        if not hhmm or hhmm in seen:
            continue
        seen.add(hhmm)
        charge_raw = attrs.get("reservation_charge")
        charge = charge_raw.strip() if isinstance(charge_raw, str) and charge_raw.strip() else None
        slot: dict[str, Any] = {
            "time": hhmm,
            "label": raw_val.strip(),
        }
        if charge is not None:
            slot["reservation_charge"] = charge
        vocate = attrs.get("vocate_time")
        if vocate and vocate.strip():
            slot["vacate_time"] = vocate.strip()
        slots.append(slot)
    return sorted(slots, key=lambda s: s["time"])


_PRICE_LABEL_RE = re.compile(
    r"^(?:\$+|B+(?:\s*\([<>B0-9,.\s-]+\))?|(?:Less than|More than)\s*[￥¥$Rp฿]|[￥¥฿]\s*\d|\$+\s*\()",
    re.I,
)


def _looks_like_price(text: str) -> bool:
    return bool(_PRICE_LABEL_RE.match(text.strip()))


def parse_search_cards(content_html: str | None, city: str = "singapore") -> list[dict[str, Any]]:
    """Parse rendered ``<li class="card_container ...">`` items from ``get_merchant_result``."""
    if not content_html or not isinstance(content_html, str):
        return []
    starts = [m.start() for m in _CARD_START_RE.finditer(content_html)]
    if not starts:
        return []
    items: list[dict[str, Any]] = []
    for idx, start in enumerate(starts):
        end = starts[idx + 1] if idx + 1 < len(starts) else len(content_html)
        block = content_html[start:end]
        head_end = block.find(">")
        li_attrs = _parse_attrs(block[:head_end]) if head_end != -1 else {}
        rid = (li_attrs.get("data-scribe-restaurant-id") or li_attrs.get("rezid") or "").strip() or None
        location = (li_attrs.get("location") or "").strip() or None
        menu_avail = li_attrs.get("data-scribe-menu-avail") == "true"
        deal_avail = li_attrs.get("data-scribe-deal-avail") == "true"
        vendor_type = (li_attrs.get("vendor_type") or "").strip() or None

        slug = None
        href_match = re.search(
            r'href=["\'](?:/[a-z-]+-restaurants)?/restaurant/([a-z0-9][a-z0-9_-]{1,160})["\']',
            block,
            re.I,
        )
        if href_match:
            slug = href_match.group(1)

        name = None
        h2_match = re.search(r"<h2[^>]*>(.*?)</h2>", block, re.S | re.I)
        if h2_match:
            name = _strip_tags(h2_match.group(1)) or None

        if not slug and not name:
            continue

        photo = None
        img_match = re.search(r'(?:data-src|src)=["\'](https://static\.chope\.co/uploads/[^"\']+)["\']', block, re.I)
        if img_match:
            photo = photo_url(img_match.group(1))

        rating = None
        reviews = None
        rt_match = re.search(
            r"<span>\s*(\d+(?:\.\d+)?)\s*</span>\s*<span>\s*\((\d[\d,]*)\s*(?:reviews?|รีวิว|ulasan|条?评论|則?評論)\)\s*</span>",
            block,
            re.S | re.I,
        )
        if rt_match:
            rating = parse_rating(rt_match.group(1))
            reviews = int(rt_match.group(2).replace(",", ""))

        price_range = None
        pr_match = re.search(r'class=["\'][^"\']*select-price[^"\']*["\'][^>]*>\s*([^<\s]+)\s*<', block, re.I)
        if pr_match:
            price_range = html_lib.unescape(pr_match.group(1)).strip() or None

        categories: list[str] = []
        meta_ul = re.search(r'<ul[^>]*class=["\'][^"\']*content_thi[^"\']*["\'][^>]*>(.*?)</ul>', block, re.S | re.I)
        if meta_ul:
            loc_lower = (location or "").casefold()
            for li_m in re.finditer(r"<li[^>]*>(.*?)</li>", meta_ul.group(1), re.S | re.I):
                raw_li = li_m.group(1)
                if "select-price" in raw_li:
                    continue
                label = _strip_tags(raw_li)
                if not label:
                    continue
                if price_range is None and _looks_like_price(label):
                    price_range = label
                    continue
                if loc_lower and label.casefold() == loc_lower:
                    continue
                if label not in categories:
                    categories.append(label)

        highlight = None
        hl_m = re.search(r'<div[^>]*class=["\'][^"\']*deals[^"\']*["\'][^>]*>(.*?)</div>', block, re.S | re.I)
        if hl_m:
            highlight = _strip_tags(hl_m.group(1)) or None

        menu_pdf_url = None
        pdf_m = re.search(
            r'class=["\'][^"\']*menu_btn[^"\']*["\'][^>]*>.*?href=["\'](https://static\.chope\.co/uploads/[^"\']+\.pdf[^"\']*)["\']',
            block,
            re.S | re.I,
        )
        if pdf_m:
            menu_pdf_url = html_lib.unescape(pdf_m.group(1).strip())

        item: dict[str, Any] = {
            "slug": slug,
            "rid": rid,
            "name": name,
            "location": location,
            "photo_url": photo,
            "rating": rating,
            "reviews": reviews,
            "price_range": price_range,
            "categories": categories,
            "menu_available": menu_avail,
            "deal_available": deal_avail,
            "vendor_type": vendor_type,
            "city": city,
        }
        if highlight:
            item["highlight"] = highlight
        if menu_pdf_url:
            item["menu_pdf_url"] = menu_pdf_url
        items.append(item)
    return items


def parse_detail_html(page_html: str | None, *, city: str = "singapore", slug: str | None = None) -> dict[str, Any]:
    """Extract structured detail, reviews, photos, menu PDFs, Menu Highlights, and hours."""
    if not page_html or not isinstance(page_html, str):
        return {}
    out: dict[str, Any] = {"city": city, "slug": slug}

    # 1. Booking rid
    rid_match = re.search(r'id=["\']rid["\'][^>]*value=["\']([^"\']+)["\']', page_html, re.I)
    if rid_match:
        out["rid"] = rid_match.group(1).strip()

    # 2. JSON-LD Restaurant object
    for m in _LD_JSON_RE.finditer(page_html):
        raw = m.group(1).strip()
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and obj.get("@type") == "Restaurant":
            out["ld_json"] = obj
            break

    # 2b. Localized name fallback from <h1> when JSON-LD is absent (e.g. Shanghai/Beijing)
    h1_m = re.search(r"<h1[^>]*>(.*?)</h1>", page_html, re.S | re.I)
    if h1_m:
        h1_name = _strip_tags(h1_m.group(1))
        if h1_name:
            out["name"] = h1_name

    # 3. Gallery photos (full-size uploads, excluding menu PDFs and thumbnails, deduped ignoring ?date=)
    photos: list[str] = []
    seen_photo_keys: set[str] = set()

    def add_photo(url: Any) -> None:
        cleaned = photo_url(url)
        if not cleaned:
            return
        base_key = cleaned.split("?", 1)[0]
        if base_key.lower().endswith(".pdf"):
            return
        if "/s-" in cleaned or "/p-1x0x0x" in cleaned:
            return
        if base_key not in seen_photo_keys:
            seen_photo_keys.add(base_key)
            photos.append(cleaned)

    ld = out.get("ld_json")
    if isinstance(ld, dict):
        imgs = ld.get("image")
        if isinstance(imgs, list):
            for img in imgs:
                add_photo(img)
        elif isinstance(imgs, str):
            add_photo(imgs)

    for m in re.finditer(
        r'(?:data-original|data-src|src)=["\'](https://static\.chope\.co/uploads/[^"\']+\.(?:jpg|jpeg|png|webp)(?:\?[^"\']*)?)["\']',
        page_html,
        re.I,
    ):
        add_photo(m.group(1))
    out["photos"] = photos

    # 4. Menu PDFs (dishes_box)
    menu_pdfs: list[dict[str, Any]] = []
    seen_pdfs: set[str] = set()
    for m in re.finditer(
        r'<div[^>]*class=["\'][^"\']*dishes_box["\'][^>]*data-url=["\']([^"\']+)["\'][^>]*>(.{0,800}?)<p[^>]*>(.*?)</p>',
        page_html,
        re.S | re.I,
    ):
        pdf_url = html_lib.unescape(m.group(1).strip())
        if not pdf_url.startswith("https://static.chope.co/") or pdf_url in seen_pdfs:
            continue
        seen_pdfs.add(pdf_url)
        inner = m.group(2)
        title_m = re.search(r'data-menu-name-scribe=["\']([^"\']+)["\']', inner, re.I)
        title = _strip_tags(title_m.group(1) if title_m else m.group(3))
        menu_pdfs.append({"name": title or "Menu", "url": pdf_url, "type": "pdf"})
    out["menu_pdfs"] = menu_pdfs

    # 5. Menu Highlights (love_dishes_box)
    dishes: list[dict[str, Any]] = []
    seen_dishes: set[tuple] = set()
    for m in re.finditer(
        r'<div[^>]*class=["\'][^"\']*love_dishes_box[^"\']*["\'][^>]*>(.*?)</div>\s*(?=<div[^>]*class=["\']love_dishes_box|</div>\s*</div>)',
        page_html,
        re.S | re.I,
    ):
        inner = m.group(1)
        p_tags = re.findall(r"<p([^>]*)>(.*?)</p>", inner, re.S | re.I)
        if not p_tags:
            continue
        dish_name = _strip_tags(p_tags[0][1])
        if not dish_name:
            continue
        entry: dict[str, Any] = {"name": dish_name}
        if len(p_tags) > 1:
            desc = _strip_tags(p_tags[1][1])
            if desc:
                entry["description"] = desc
        pic_m = re.search(r'data-original=["\'](https://static\.chope\.co/uploads/[^"\']+)["\']', inner, re.I)
        if pic_m:
            pic = photo_url(pic_m.group(1))
            if pic:
                entry["photo_url"] = pic
        key = (dish_name.casefold(), entry.get("description"), entry.get("photo_url"))
        if key not in seen_dishes:
            seen_dishes.add(key)
            dishes.append(entry)
    out["menu_highlights"] = dishes

    # 6. Operating hours
    hours_parts: list[str] = []
    for day in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"):
        dm = re.search(
            rf"\b({day})\b\s*(?:<[^>]+>\s*)*([0-9]{{1,2}}:[0-9]{{2}}\s*[AP]M[^<\n]{{0,60}}|Closed)",
            page_html,
            re.I,
        )
        if dm:
            hours_parts.append(f"{day[:3]} {_strip_tags(dm.group(2))}")
    if not hours_parts:
        # Fallback for compact formats like "Mon-Thu: 10am-10pm Fri-Sun: 8am-11pm",
        # "Mon-Sun: 11am-11pm", or Indonesian "Senin-Kamis: 10.00-22.00".
        for cm in re.finditer(
            r"\b((?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)(?:\s*[-–]\s*(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun))?|Daily)\s*:\s*"
            r"([0-9]{1,2}(?::[0-9]{2})?\s*[ap]m\s*[-–]\s*[0-9]{1,2}(?::[0-9]{2})?\s*[ap]m|Closed)",
            page_html,
            re.I,
        ):
            entry = f"{_strip_tags(cm.group(1))} {_strip_tags(cm.group(2))}"
            if entry not in hours_parts:
                hours_parts.append(entry)
    if not hours_parts:
        for im in re.finditer(
            r"\b((?:Senin|Selasa|Rabu|Kamis|Jumat|Sabtu|Minggu)(?:\s*[-–]\s*(?:Senin|Selasa|Rabu|Kamis|Jumat|Sabtu|Minggu))?)\s*:\s*"
            r"([0-9]{1,2}[.:][0-9]{2}\s*[-–]\s*[0-9]{1,2}[.:][0-9]{2}|Tutup)",
            page_html,
            re.I,
        ):
            entry = f"{_strip_tags(im.group(1))} {_strip_tags(im.group(2))}"
            if entry not in hours_parts:
                hours_parts.append(entry)
    if not hours_parts:
        zh_h = re.search(
            r"<h3[^>]*>\s*(?:营业时间|營業時間)\s*</h3>\s*(?:<span[^>]*>\s*)?(.*?)</(?:span|div|p)>",
            page_html,
            re.S | re.I,
        )
        if zh_h:
            zh_text = _strip_tags(zh_h.group(1))
            if zh_text:
                hours_parts.append(zh_text)
    out["hours"] = " / ".join(hours_parts) if hours_parts else None

    # 6b. Geo fallback from v-latitude / v-longitude attributes (when JSON-LD is absent, e.g. Shanghai)
    lat_m = re.search(r'v-latitude=["\'](-?\d+(?:\.\d+)?)["\']', page_html, re.I)
    lng_m = re.search(r'v-longitude=["\'](-?\d+(?:\.\d+)?)["\']', page_html, re.I)
    if lat_m and lng_m:
        try:
            out["geo"] = {"lat": float(lat_m.group(1)), "lng": float(lng_m.group(1))}
        except ValueError:
            pass

    # 6c. Address fallback from the location block (e.g. Shanghai/Beijing pages without JSON-LD)
    if "ld_json" not in out:
        loc_m = re.search(
            r'<h3[^>]*>\s*(?:Location|Address|位置|地址|ที่ตั้ง|Lokasi)\s*</h3>\s*'
            r'<span[^>]*>(.*?)<a\b[^>]*href=["\'][^"\']*(?:map\.baidu|google\.com/maps|maps\.google)',
            page_html,
            re.S | re.I,
        )
        if loc_m:
            paras = re.findall(r"<p[^>]*>(.*?)</p>", loc_m.group(1), re.S | re.I)
            addr_text = _strip_tags(paras[-1].replace("<br>", " ").replace("<br/>", " ")) if paras else _strip_tags(loc_m.group(1))
            if addr_text:
                out["address"] = addr_text

    # 7. Price range fallback from page header
    pr_m = re.search(r"price-range-scribe.*?<font[^>]*>([^<]+)</font>", page_html, re.S | re.I)
    if pr_m:
        out["price_range"] = html_lib.unescape(pr_m.group(1)).strip() or None

    # 8. Categories (cuisines) and area/location tags
    categories: list[str] = []
    for cm in re.finditer(r'href=["\'][^"\']*restaurant-search/cuisine/[^"\']*["\'][^>]*>(.*?)</a>', page_html, re.S | re.I):
        label = _strip_tags(cm.group(1))
        if label and label not in categories:
            categories.append(label)

    areas: list[str] = []
    for am in re.finditer(r'href=["\'][^"\']*restaurant-search/(?:location|area)/[^"\']*["\'][^>]*>(.*?)</a>', page_html, re.S | re.I):
        label = _strip_tags(am.group(1))
        if label and label not in areas:
            areas.append(label)

    if not categories or not areas:
        bar_m = re.search(r'class=["\'][^"\']*v-category_bar[^"\']*["\'][^>]*>(.*?)</ul>', page_html, re.S | re.I)
        if bar_m:
            bar_items: list[str] = []
            for li_m in re.finditer(r"<li[^>]*>(.*?)</li>", bar_m.group(1), re.S | re.I):
                raw_li = li_m.group(1)
                if "price-range-scribe" in raw_li or "v-km_calc" in raw_li:
                    continue
                label = _strip_tags(raw_li)
                if label and not _looks_like_price(label):
                    bar_items.append(label)
            if not areas and bar_items:
                areas.append(bar_items[0])
            if not categories and len(bar_items) > 1:
                for label in bar_items[1:]:
                    if label not in categories:
                        categories.append(label)

    out["categories"] = categories
    if areas:
        out["area"] = areas[0]

    # 9. Customer reviews (list_review_item) — JSON-LD omits reviewBody
    reviews_recent: list[dict[str, Any]] = []
    review_starts = [m.start() for m in re.finditer(r'<div[^>]*class=["\'][^"\']*\blist_review_item\b["\']', page_html, re.I)]
    for idx, start in enumerate(review_starts):
        end = review_starts[idx + 1] if idx + 1 < len(review_starts) else min(len(page_html), start + 2500)
        block = page_html[start:end]
        body_m = re.search(r'class=["\'][^"\']*nav_review_no_shide[^"\']*["\'][^>]*>(.*?)</p>', block, re.S | re.I)
        excerpt = _strip_tags(body_m.group(1)) if body_m else ""
        if not excerpt:
            continue
        author_m = re.search(r'class=["\'][^"\']*name_review[^"\']*["\'][^>]*>(.*?)</span>', block, re.S | re.I)
        rating_m = re.search(r'class=["\'][^"\']*stars_nav_num[^"\']*["\'][^>]*>(.*?)</span>', block, re.S | re.I)
        date_m = re.search(r'class=["\'][^"\']*data_review[^"\']*["\'][^>]*>(.*?)</span>', block, re.S | re.I)
        reviews_recent.append({
            "rating": parse_rating(_strip_tags(rating_m.group(1))) if rating_m else None,
            "author": _strip_tags(author_m.group(1)) or None if author_m else None,
            "created_at": _strip_tags(date_m.group(1)) or None if date_m else None,
            "excerpt": excerpt,
        })
    if reviews_recent:
        out["reviews_recent"] = reviews_recent

    return out


_default_open = reader("chope", _MAX_BODY, compressed=True)


def _get_text(
    url: str,
    *,
    locale: str = "en",
    referer: str | None = None,
    xhr: bool = False,
    timeout: float = 20.0,
    opener: Callable | None = None,
) -> str:
    headers = {
        "User-Agent": _USER_AGENT,
        "Accept": "application/json" if xhr else "text/html,application/xhtml+xml",
        "Accept-Language": accept_language(locale),
    }
    if xhr:
        headers["X-Requested-With"] = "XMLHttpRequest"
    if referer:
        headers["Referer"] = referer
    request = urllib.request.Request(url, headers=headers)
    body = send(request, timeout, opener or _default_open, "chope", _MAX_BODY)
    return body.decode("utf-8", errors="replace")


def _post_form_json(
    url: str,
    params: dict[str, Any],
    *,
    referer: str | None = None,
    timeout: float = 20.0,
    opener: Callable | None = None,
) -> dict[str, Any]:
    encoded = urlencode({k: v for k, v in params.items() if v is not None}).encode("utf-8")
    headers = {
        "User-Agent": _USER_AGENT,
        "Accept": "application/json, text/javascript, */*; q=0.01",
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "X-Requested-With": "XMLHttpRequest",
    }
    if referer:
        headers["Referer"] = referer
    request = urllib.request.Request(url, data=encoded, headers=headers, method="POST")
    body = send(request, timeout, opener or _default_open, "chope", _MAX_BODY)
    raw = body.decode("utf-8", errors="replace").strip()
    data = json.loads(raw) if raw else {}
    return data if isinstance(data, dict) else {}


def search_restaurants(
    city: str,
    *,
    keyword: str | None = None,
    cuids: str | list[str] | None = None,
    loids: str | list[str] | None = None,
    ops: str | list[str] | None = None,
    sort: str | int | None = None,
    page: int = 0,
    restaurant_type: str = "all",
    date: str | None = None,
    time: str | None = None,
    adults: int | None = None,
    children: int = 0,
    locale: str = "en",
    timeout: float = 20.0,
    opener: Callable | None = None,
) -> dict[str, Any]:
    """Query ``/{city}-restaurants/category/get_merchant_result`` and parse its cards."""
    city_slug = (city or "singapore").strip().lower().removesuffix("-restaurants")
    code = lang_code(locale)
    params: dict[str, Any] = {
        "restaurant_keyword": (keyword or "").strip(),
        "page": max(0, int(page)),
        "restaurant_type": restaurant_type,
    }
    if code != "en_US":
        params["lang"] = code
    for key, val in (("cuids", cuids), ("loids", loids), ("ops", ops)):
        if isinstance(val, (list, tuple)):
            joined = ",".join(str(v).strip() for v in val if str(v).strip())
            if joined:
                params[key] = joined
        elif isinstance(val, str) and val.strip():
            params[key] = val.strip()
    order_val = val if isinstance((val := sort), int) else sort_code(sort)
    if order_val is not None:
        params["order"] = order_val
    if date:
        params["date"] = date
    # Note: Passing `time=` to get_merchant_result triggers a Chope backend bug
    # (voucher_presearch converts it to a unix timestamp and returns 0 cards).
    # Omit `time=` here and verify exact slot availability via `get_times`.
    if adults:
        params["adults"] = int(adults)
        params["children"] = max(0, int(children))

    url = f"{WEB_BASE}/{city_slug}-restaurants/category/get_merchant_result?{urlencode(params)}"
    referer = f"{WEB_BASE}/{city_slug}-restaurants/category/restaurant/2?pretype=reservation"
    raw = _get_text(url, locale=locale, referer=referer, xhr=True, timeout=timeout, opener=opener)
    data = json.loads(raw)
    if not isinstance(data, dict):
        return {"items": [], "page": 0, "loadmore": False}
    return {
        "items": parse_search_cards(data.get("content"), city=city_slug),
        "page": int(data.get("page") or 0),
        "loadmore": bool(data.get("loadmore")),
        "is_empty": bool(data.get("is_empty")),
    }


def restaurant_detail(
    slug: str,
    *,
    city: str = "singapore",
    locale: str = "en",
    timeout: float = 20.0,
    opener: Callable | None = None,
) -> dict[str, Any]:
    """Fetch and parse a single Chope restaurant detail page over pure HTTP."""
    city_slug = (city or "singapore").strip().lower().removesuffix("-restaurants")
    ident = restaurant_id(slug)
    if not ident:
        raise ValueError("Chope detail needs a restaurant URL or slug")
    code = lang_code(locale)
    url = f"{WEB_BASE}/{city_slug}-restaurants/restaurant/{ident}"
    if code != "en_US":
        url = f"{url}?lang={code}"
    page_html = _get_text(url, locale=locale, referer=f"{WEB_BASE}/{city_slug}-restaurants", timeout=timeout, opener=opener)
    return parse_detail_html(page_html, city=city_slug, slug=ident)


def get_times(
    rid: str,
    date: str,
    *,
    city: str = "singapore",
    adults: int = 2,
    children: int = 0,
    selected_time: str = "",
    timeout: float = 20.0,
    opener: Callable | None = None,
) -> list[dict[str, Any]]:
    """POST ``/{city}-restaurants/categories/get_times`` and return parsed slots."""
    city_slug = (city or "singapore").strip().lower().removesuffix("-restaurants")
    url = f"{WEB_BASE}/{city_slug}-restaurants/categories/get_times"
    payload = _post_form_json(
        url,
        {
            "rid": rid,
            "date": date,
            "selected_time": selected_time or "",
            "adults": int(adults or 2),
            "children": max(0, int(children or 0)),
            "reservation_id": 0,
        },
        referer=f"{WEB_BASE}/{city_slug}-restaurants",
        timeout=timeout,
        opener=opener,
    )
    if payload.get("code") not in (None, 200):
        return []
    return parse_times_html(payload.get("data"))


def get_availability_sections(
    rid: str,
    date: str,
    time: str,
    *,
    city: str = "singapore",
    adults: int = 2,
    children: int = 0,
    timeout: float = 20.0,
    opener: Callable | None = None,
) -> list[dict[str, Any]]:
    """POST ``/{city}-restaurants/categories/get_availability_section`` for seating areas."""
    city_slug = (city or "singapore").strip().lower().removesuffix("-restaurants")
    url = f"{WEB_BASE}/{city_slug}-restaurants/categories/get_availability_section"
    payload = _post_form_json(
        url,
        {
            "rid": rid,
            "date": date,
            "time": time,
            "adults": int(adults or 2),
            "children": max(0, int(children or 0)),
            "smart_level": 1,
            "from_new_mdp": 1,
        },
        referer=f"{WEB_BASE}/{city_slug}-restaurants",
        timeout=timeout,
        opener=opener,
    )
    result = ((payload.get("data") or {}).get("result")) if isinstance(payload.get("data"), dict) else None
    if not isinstance(result, list):
        return []
    sections: list[dict[str, Any]] = []
    for entry in result:
        if not isinstance(entry, dict):
            continue
        sections.append({
            "id": entry.get("section_id"),
            "name": (entry.get("section_name") or "").strip() or None,
            "available": entry.get("status") == 1,
            "description": (entry.get("section_desc") or "").strip() or None,
        })
    return sections

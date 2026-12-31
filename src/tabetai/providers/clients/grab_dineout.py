"""Pure HTTP client for Grab Dine Out (``dineout.grab.com``).

Covers all six Grab Dine Out markets using public HTML / Next.js RSC pages:

- Singapore (SG): ``/sg/en``, ``/sg/ms`` (16 areas, 15 cuisines)
- Malaysia (MY): ``/my/en``, ``/my/ms`` (11 areas, 15 cuisines)
- Thailand (TH): ``/th/en``, ``/th/th`` (19 areas, 16 cuisines)
- Indonesia (ID): ``/id/en``, ``/id/id`` (12 areas, 15 cuisines)
- Philippines (PH): ``/ph/en`` (15 areas, 15 cuisines)
- Vietnam (VN): ``/vn/en``, ``/vn/vi`` (15 areas, 15 cuisines)

Reads listing pages (``/{cc}/{lang}/areas/{slug}``, ``/{cc}/{lang}/cuisines/{slug}``,
and ``/{cc}/{lang}`` with ``?page=N``) and restaurant detail pages
(``/{cc}/{lang}/restaurants/{slug}--{id}``). Never submits, edits, or cancels bookings.
"""

from __future__ import annotations

import html as html_lib
import json
import re
from typing import Any
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request

from tabetai.providers.clients import listing
from tabetai.providers.transport.reading import reader, reject_html

WEB_BASE = "https://dineout.grab.com"
_HOSTS = frozenset({"dineout.grab.com", "www.dineout.grab.com"})
_IMAGE_HOSTS = frozenset({"huawei-food-cms.grab.com", "assets-mobile.grab.com"})
_MAX_BODY = 3_000_000
_TIMEOUT = 15

# Verified from sitemaps/{cc}-en.xml on 2026-12-30.
MARKETS: tuple[str, ...] = ("SG", "MY", "TH", "ID", "PH", "VN")

_MARKET_LANGS: dict[str, tuple[str, ...]] = {
    "SG": ("en", "ms"),
    "MY": ("en", "ms"),
    "TH": ("en", "th"),
    "ID": ("en", "id"),
    "PH": ("en",),
    "VN": ("en", "vi"),
}

_LANG_ALIASES: dict[str, str] = {
    "bm": "ms",
    "in": "id",
    "vn": "vi",
}

_ACCEPT_LANGUAGE: dict[str, str] = {
    "en": "en-US,en;q=0.9",
    "ms": "ms-MY,ms;q=0.9,en;q=0.8",
    "th": "th-TH,th;q=0.9,en;q=0.8",
    "id": "id-ID,id;q=0.9,en;q=0.8",
    "vi": "vi-VN,vi;q=0.9,en;q=0.8",
}

# Exact area slugs verified on https://dineout.grab.com/sitemaps/{cc}-en.xml (2026-12-30).
MARKET_AREAS: dict[str, tuple[str, ...]] = {
    "SG": (
        "bugis", "cbd", "chinatown", "clarke-quay", "dempsey-hill", "east-coast",
        "haji-lane", "holland-village", "katong", "little-india", "marina-bay",
        "orchard", "robertson-quay", "sentosa", "telok-ayer", "tiong-bahru",
    ),
    "MY": (
        "bangsar", "bangsar-south", "bukit-bintang", "chinatown", "damansara-heights",
        "jalan-alor", "kl-sentral", "klcc", "mont-kiara", "sri-hartamas", "ttdi",
    ),
    "TH": (
        "ari", "banthat-thong", "charoen-krung", "charoen-nakhon", "chatuchak",
        "ekkamai-thonglor", "khaosan", "old-town", "phrom-phong",
        "ratchada-huai-khwang", "sathorn", "siam", "silom", "song-wat",
        "sukhumvit", "tha-tien", "victory-monument", "wang-lang", "yaowarat",
    ),
    "ID": (
        "blok-m", "gunawarman", "kelapa-gading", "kemang", "kota-tua", "menteng",
        "pantai-indah-kapuk-2", "pik", "scbd", "senopati", "sudirman", "tangerang",
    ),
    "PH": (
        "alabang", "bgc", "binondo", "eastwood-city", "greenhills", "kapitolyo",
        "maginhawa", "makati-cbd", "malate", "moa-bay-area", "newport-city",
        "ortigas", "poblacion-makati", "rockwell", "tomas-morato",
    ),
    "VN": (
        "ben-thanh", "binh-thanh", "bui-vien", "cholon", "district-1",
        "district-10", "district-3", "district-4", "japan-town", "phu-my-hung",
        "phu-nhuan", "tan-binh", "tan-dinh", "thao-dien", "van-kiep",
    ),
}

# Fallback area when a city-level search is given without a specific district.
_DEFAULT_AREA: dict[str, str] = {
    "SG": "orchard",
    "MY": "bukit-bintang",
    "TH": "sukhumvit",
    "ID": "senopati",
    "PH": "bgc",
    "VN": "district-1",
}

# Verified city scopes covered by Grab Dine Out public area pages (2026-12-30).
_MARKET_CITY_TOKENS: dict[str, tuple[str, ...]] = {
    "SG": ("singapore", "新加坡", "sg", "สิงคโปร์"),
    "MY": ("kuala lumpur", "kl", "klang valley", "malaysia", "吉隆坡", "馬來西亞", "巴生谷"),
    "TH": ("bangkok", "bkk", "thailand", "曼谷", "泰國", "กรุงเทพ", "กรุงเทพมหานคร", "ไทย"),
    "ID": ("jakarta", "tangerang", "indonesia", "雅加達", "坦格朗", "印尼"),
    "PH": ("manila", "metro manila", "philippines", "馬尼拉", "菲律賓"),
    "VN": ("ho chi minh", "hcmc", "saigon", "vietnam", "胡志明", "西貢", "越南", "hồ chí minh", "sài gòn", "việt nam"),
}

_AREA_ALIASES: dict[str, dict[str, str]] = {
    "SG": {
        "烏節路": "orchard", "烏節": "orchard", "orchard road": "orchard",
        "牛車水": "chinatown", "武吉士": "bugis", "濱海灣": "marina-bay",
        "克拉碼頭": "clarke-quay", "聖淘沙": "sentosa", "小印度": "little-india",
        "中峇魯": "tiong-bahru", "加東": "katong", "東海岸": "east-coast",
        "哈芝巷": "haji-lane", "荷蘭村": "holland-village", "登布西山": "dempsey-hill",
        "羅伯遜碼頭": "robertson-quay", "金融區": "cbd", "直落亞逸": "telok-ayer",
    },
    "MY": {
        "武吉免登": "bukit-bintang", "阿羅街": "jalan-alor", "雙子塔": "klcc",
        "城中城": "klcc", "孟沙": "bangsar", "中央車站": "kl-sentral",
        "茨廠街": "chinatown", "滿家樂": "mont-kiara", "白沙羅": "damansara-heights",
        "ttdi": "ttdi", "kl sentral": "kl-sentral", "klcc": "klcc",
    },
    "TH": {
        "素坤逸": "sukhumvit", "暹羅": "siam", "是隆": "silom", "沙吞": "sathorn",
        "通羅": "ekkamai-thonglor", "thonglor": "ekkamai-thonglor", "thong lo": "ekkamai-thonglor",
        "ekkamai": "ekkamai-thonglor", "澎蓬": "phrom-phong", "阿里": "ari",
        "耀華力": "yaowarat", "唐人街": "yaowarat", "考山路": "khaosan",
        "洽圖洽": "chatuchak", "勝利紀念碑": "victory-monument",
        "石龍軍路": "charoen-krung", "老城區": "old-town", "松瓦路": "song-wat",
        "拉差達": "ratchada-huai-khwang", "banthat thong": "banthat-thong",
        "สุขุมวิท": "sukhumvit", "สยาม": "siam", "สีลม": "silom", "สาทร": "sathorn",
        "ทองหล่อ": "ekkamai-thonglor", "เอกมัย": "ekkamai-thonglor", "พร้อมพงษ์": "phrom-phong",
        "อารีย์": "ari", "เยาวราช": "yaowarat", "ข้าวสาร": "khaosan", "จตุจักร": "chatuchak",
        "อนุสาวรีย์ชัย": "victory-monument", "เจริญกรุง": "charoen-krung",
    },
    "ID": {
        "senopati": "senopati", "scbd": "scbd", "sudirman": "sudirman",
        "menteng": "menteng", "kemang": "kemang", "pik": "pik",
        "pik 2": "pantai-indah-kapuk-2", "blok m": "blok-m",
        "kelapa gading": "kelapa-gading", "kota tua": "kota-tua",
        "tangerang": "tangerang", "gunawarman": "gunawarman",
    },
    "PH": {
        "bgc": "bgc", "bonifacio global city": "bgc", "makati": "makati-cbd",
        "poblacion": "poblacion-makati", "binondo": "binondo", "malate": "malate",
        "ortigas": "ortigas", "moa": "moa-bay-area", "mall of asia": "moa-bay-area",
        "rockwell": "rockwell", "greenhills": "greenhills", "alabang": "alabang",
        "eastwood": "eastwood-city", "kapitolyo": "kapitolyo", "maginhawa": "maginhawa",
        "tomas morato": "tomas-morato", "newport": "newport-city",
    },
    "VN": {
        "第一郡": "district-1", "1郡": "district-1", "d1": "district-1", "quan 1": "district-1", "quận 1": "district-1",
        "第三郡": "district-3", "d3": "district-3", "quan 3": "district-3", "quận 3": "district-3",
        "第四郡": "district-4", "d4": "district-4", "quan 4": "district-4", "quận 4": "district-4",
        "第十郡": "district-10", "d10": "district-10", "quan 10": "district-10", "quận 10": "district-10",
        "濱城市場": "ben-thanh", "檳城市場": "ben-thanh", "bến thành": "ben-thanh",
        "草田": "thao-dien", "thảo điền": "thao-dien",
        "富美興": "phu-my-hung", "phú mỹ hưng": "phu-my-hung",
        "堤岸": "cholon", "chợ lớn": "cholon",
        "日本街": "japan-town", "碧文街": "bui-vien", "bùi viện": "bui-vien",
        "平盛": "binh-thanh", "bình thạnh": "binh-thanh",
        "富潤": "phu-nhuan", "phú nhuận": "phu-nhuan",
        "新平": "tan-binh", "tân bình": "tan-binh",
        "新定": "tan-dinh", "tân định": "tan-dinh",
    },
}

# Exact cuisine slugs verified on https://dineout.grab.com/sitemaps/{cc}-en.xml (2026-12-30).
MARKET_CUISINES: dict[str, tuple[str, ...]] = {
    "SG": (
        "buffet-restaurants", "cafes-brunch-restaurants", "chinese-restaurants",
        "dim-sum-restaurants", "halal-restaurants", "hotpot-restaurants",
        "indian-restaurants", "italian-restaurants", "japanese-restaurants",
        "korean-bbq-restaurants", "korean-restaurants", "seafood-restaurants",
        "thai-restaurants", "vietnamese-restaurants", "western-restaurants",
    ),
    "MY": (
        "buffet-restaurants", "cafes-brunch-restaurants", "chinese-restaurants",
        "dim-sum-restaurants", "halal-restaurants", "hotpot-restaurants",
        "indian-restaurants", "italian-restaurants", "japanese-restaurants",
        "korean-bbq-restaurants", "korean-restaurants", "seafood-restaurants",
        "thai-restaurants", "vietnamese-restaurants", "western-restaurants",
    ),
    "TH": (
        "bbq-grill-restaurants", "buffet-restaurants", "cafes-brunch-restaurants",
        "chinese-restaurants", "french-restaurants", "hotpot-restaurants",
        "indian-restaurants", "italian-restaurants", "japanese-restaurants",
        "korean-bbq-restaurants", "korean-restaurants", "seafood-restaurants",
        "thai-restaurants", "vegetarian-restaurants", "vietnamese-restaurants",
        "western-restaurants",
    ),
    "ID": (
        "buffet-restaurants", "cafes-brunch-restaurants", "chinese-restaurants",
        "dim-sum-restaurants", "halal-restaurants", "hotpot-restaurants",
        "indonesian-restaurants", "italian-restaurants", "japanese-restaurants",
        "korean-bbq-restaurants", "korean-restaurants", "seafood-restaurants",
        "thai-restaurants", "vietnamese-restaurants", "western-restaurants",
    ),
    "PH": (
        "buffet-restaurants", "cafes-brunch-restaurants", "chinese-restaurants",
        "filipino-restaurants", "hotpot-restaurants", "indian-restaurants",
        "italian-restaurants", "japanese-restaurants", "korean-bbq-restaurants",
        "korean-restaurants", "seafood-restaurants", "steak-restaurants",
        "thai-restaurants", "vietnamese-restaurants", "western-restaurants",
    ),
    "VN": (
        "bbq-grill-restaurants", "buffet-restaurants", "cafes-brunch-restaurants",
        "chinese-restaurants", "dim-sum-restaurants", "french-restaurants",
        "hotpot-restaurants", "italian-restaurants", "japanese-restaurants",
        "korean-bbq-restaurants", "korean-restaurants", "seafood-restaurants",
        "thai-restaurants", "vegetarian-restaurants", "vietnamese-restaurants",
    ),
}

_CUISINE_KEYWORDS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("korean bbq", "kbbq", "韓式烤肉", "韓國烤肉", "韓式燒肉", "samgyeopsal", "삼겹살", "韓国焼肉", "ปิ้งย่างเกาหลี", "nướng hàn quốc"), "korean-bbq-restaurants"),
    (("bbq", "grill", "燒烤", "烤肉", "yakiniku", "燒肉", "焼肉", "야키니쿠", "바베큐", "ปิ้งย่าง", "nướng", "panggang"), "bbq-grill-restaurants"),
    (("buffet", "吃到飽", "自助餐", "放題", "all you can eat", "食べ放題", "ビュッフェ", "뷔페", "บุฟเฟ่ต์", "บุฟเฟต์", "bufet", "prasmanan"), "buffet-restaurants"),
    (("cafe", "café", "brunch", "咖啡", "早午餐", "甜點", "bakery", "カフェ", "카페", "คาเฟ่", "kafe", "cà phê", "tiệm bánh"), "cafes-brunch-restaurants"),
    (("dim sum", "飲茶", "港點", "點心", "yum cha", "딤섬", "ติ่มซำ", "dimsum"), "dim-sum-restaurants"),
    (("hotpot", "hot pot", "火鍋", "涮涮鍋", "shabu", "mala", "麻辣", "鍋", "샤브샤브", "마라", "หม้อไฟ", "ชาบู", "หมาล่า", "lẩu", "steamboat"), "hotpot-restaurants"),
    (("japanese", "sushi", "ramen", "omakase", "izakaya", "tempura", "udon", "soba", "日本料理", "日式", "壽司", "拉麵", "居酒屋", "懷石", "天婦羅", "烏龍麵", "寿司", "ラーメン", "스시", "라멘", "ญี่ปุ่น", "ซูชิ", "ราเมง", "ราเมน", "jepang", "jepun", "nhật", "món nhật"), "japanese-restaurants"),
    (("korean", "韓國", "韓式", "韓料", "bibimbap", "kimchi", "韓国", "한국", "한식", "เกาหลี", "masakan korea", "hàn quốc", "món hàn"), "korean-restaurants"),
    (("chinese", "中餐", "中式", "川菜", "粵菜", "廣東", "台灣", "taiwanese", "cantonese", "sichuan", "中華", "중식", "อาหารจีน", "masakan cina", "món hoa", "trung quốc"), "chinese-restaurants"),
    (("thai", "泰式", "泰國", "tomyum", "tom yum", "pad thai", "タイ", "태국", "อาหารไทย", "món thái"), "thai-restaurants"),
    (("vietnamese", "越南", "越式", "pho", "banh mi", "河粉", "ベトナム", "베트남", "เวียดนาม", "món việt", "phở", "bánh mì"), "vietnamese-restaurants"),
    (("indian", "印度", "curry", "咖哩", "tandoori", "インド", "인도", "อาหารอินเดีย", "masakan india", "ấn độ"), "indian-restaurants"),
    (("italian", "義大利", "義式", "pasta", "pizza", "披薩", "義大利麵", "イタリアン", "이탈리안", "อิตาเลียน", "italia", "món ý"), "italian-restaurants"),
    (("french", "法式", "法國", "bistro", "フレンチ", "프랑스", "ฝรั่งเศส", "perancis", "món pháp"), "french-restaurants"),
    (("seafood", "海鮮", "crab", "lobster", "oyster", "シーフード", "해산물", "อาหารทะเล", "ซีฟู้ด", "hải sản", "makanan laut"), "seafood-restaurants"),
    (("steak", "牛排", "steakhouse", "ステーキ", "스테이크", "สเต็ก", "steik", "bít tết"), "steak-restaurants"),
    (("halal", "清真", "哈拉", "ハラール", "할랄", "ฮาลาล"), "halal-restaurants"),
    (("vegetarian", "vegan", "素食", "蔬食", "ベジタリアン", "비건", "มังสวิรัติ", "อาหารเจ", "món chay", "ăn chay"), "vegetarian-restaurants"),
    (("indonesian", "印尼", "nasi", "padang", "インドネシア", "인도네시아", "อาหารอินโด", "masakan indonesia"), "indonesian-restaurants"),
    (("filipino", "菲律賓", "adobo", "sinigang", "sisig", "フィリピン", "필리핀"), "filipino-restaurants"),
    (("western", "西式", "西餐", "burger", "漢堡", "洋食", "양식", "อาหารฝรั่ง", "masakan barat"), "western-restaurants"),
)

_ID_RE = re.compile(r"^\d+-[A-Z0-9]{8,}$")
_PATH_ID_RE = re.compile(r"/[a-z]{2}/[a-z]{2}/restaurants/[a-z0-9-]+--(\d+-[A-Z0-9]+)(?:[/?#]|$)")
_PATH_FULL_RE = re.compile(r"^/([a-z]{2})/([a-z]{2})/restaurants/([a-z0-9-]+--\d+-[A-Z0-9]+)$")
_RSC_PUSH_RE = re.compile(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)', re.S)
_JSONLD_RE = re.compile(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.S)
_CARD_HREF_RE = re.compile(
    r'data-merchant-id="(\d+-[A-Z0-9]+)"[^>]*href="(/[a-z]{2}/[a-z]{2}/restaurants/[a-z0-9-]+--\d+-[A-Z0-9]+)"'
)
_CARD_HREF_ALT_RE = re.compile(
    r'href="(/[a-z]{2}/[a-z]{2}/restaurants/[a-z0-9-]+--(\d+-[A-Z0-9]+))"'
)
_MERCHANT_START_RE = re.compile(r'"merchant":(\{"id":"\d+-[A-Z0-9]+")')
_NEXT_REDIRECT_RE = re.compile(r'NEXT_REDIRECT;[^;]+;(/[^;\\"]+);')

_default_open = reader("grab_dineout", _MAX_BODY, compressed=True)


def is_grab_dineout_host(host: str | None) -> bool:
    return bool(host and host.lower() in _HOSTS)


def is_image_host(host: str | None) -> bool:
    return bool(host and host.lower() in _IMAGE_HOSTS)


def normalize_market(market: str | None) -> str | None:
    code = (market or "").strip().upper()
    return code if code in MARKETS else None


def resolve_lang(market: str, locale: str | None = None) -> str:
    """Return the Grab Dine Out path language for ``market`` (defaults to ``en``)."""
    allowed = _MARKET_LANGS.get(market.upper(), ("en",))
    if locale:
        low = locale.strip().lower().split("-")[0]
        low = _LANG_ALIASES.get(low, low)
        if low in allowed:
            return low
    return allowed[0]


def _rewrite_path_lang(path: str, locale: str | None) -> str:
    if not locale:
        return path
    match = _PATH_FULL_RE.match(path)
    if not match:
        return path
    cc, _cur_lang, rest = match.groups()
    want_lang = resolve_lang(cc.upper(), locale)
    return f"/{cc}/{want_lang}/restaurants/{rest}"


def restaurant_id(value: Any) -> str | None:
    """Extract Grab Dine Out merchant id (e.g. ``4-C26HRBCUVYXJWE``) from an id or URL."""
    return listing.place_id(
        value,
        bare=_ID_RE.fullmatch,
        path=_PATH_ID_RE.search,
        owns=is_grab_dineout_host,
    )


def restaurant_url(value: Any, *, market: str = "SG", locale: str | None = None) -> str | None:
    """Return a canonical HTTPS Grab Dine Out restaurant URL, optionally localized."""
    if not isinstance(value, str) or not (text := value.strip()):
        return None
    if text.startswith("https://"):
        parts = urlsplit(text)
        if not parts.username and not parts.password and is_grab_dineout_host(parts.hostname):
            return f"{WEB_BASE}{_rewrite_path_lang(parts.path, locale)}"
        return None
    if text.startswith("/"):
        if _PATH_FULL_RE.match(text):
            return f"{WEB_BASE}{_rewrite_path_lang(text, locale)}"
        return None
    return None


def photo_url(value: Any) -> str | None:
    """Return a validated HTTPS image URL on Grab's food CMS CDN."""
    if not isinstance(value, str) or not (text := value.strip()):
        return None
    # Unwrap Grab's own image-proxy URLs if encountered.
    if "/api/image-proxy?url=" in text:
        raw = text.split("/api/image-proxy?url=", 1)[1].split("&", 1)[0]
        from urllib.parse import unquote
        text = unquote(raw)
    return listing.photo(text, is_image_host)


def parse_rating(value: Any) -> float | None:
    return listing.rating(value)


def resolve_area_slug(market: str, area: str | None) -> str | None:
    """Match an area string to a known Grab Dine Out area slug in ``market``."""
    code = normalize_market(market)
    if not code or not area:
        return None
    allowed = MARKET_AREAS[code]
    text = area.strip()
    low = text.casefold()
    # Direct slug or space-separated match.
    candidate = re.sub(r"[^a-z0-9]+", "-", low).strip("-")
    if candidate in allowed:
        return candidate
    for slug in allowed:
        plain = slug.replace("-", " ")
        if plain in low or slug in low:
            return slug
    aliases = _AREA_ALIASES.get(code, {})
    for alias_key, slug in aliases.items():
        if alias_key in text or alias_key.casefold() in low:
            if slug in allowed:
                return slug
    return None


def default_area_slug(market: str) -> str | None:
    code = normalize_market(market)
    return _DEFAULT_AREA.get(code) if code else None


def supports_area(market: str, area: str | None = None) -> bool:
    """Return True only when ``area`` is empty, a known slug/alias, or inside the market's covered city."""
    code = normalize_market(market)
    if not code:
        return False
    if not area or not area.strip():
        return True
    if resolve_area_slug(code, area):
        return True
    low = area.strip().casefold()
    return any(listing.contains(low, tok) for tok in _MARKET_CITY_TOKENS.get(code, ()))


def resolve_cuisine_slug(market: str, *terms: str | None) -> str | None:
    """Match cuisine/keyword terms to a known Grab Dine Out cuisine slug in ``market``."""
    code = normalize_market(market)
    if not code:
        return None
    allowed = set(MARKET_CUISINES[code])
    for term in terms:
        if not term:
            continue
        low = term.strip().casefold()
        if not low:
            continue
        direct = re.sub(r"[^a-z0-9]+", "-", low).strip("-")
        if f"{direct}-restaurants" in allowed:
            return f"{direct}-restaurants"
        if direct in allowed:
            return direct
        for tokens, slug in _CUISINE_KEYWORDS:
            if slug not in allowed:
                continue
            if any(listing.contains(low, tok) for tok in tokens):
                return slug
    return None


def list_url(
    market: str,
    *,
    area_slug: str | None = None,
    cuisine_slug: str | None = None,
    page: int = 1,
    lang: str = "en",
    name: str | None = None,
) -> str:
    """Build a public Grab Dine Out listing URL."""
    cc = market.lower()
    if name:
        return f"{WEB_BASE}/{cc}/{lang}?{urlencode({'query': name})}"
    if cuisine_slug:
        base = f"{WEB_BASE}/{cc}/{lang}/cuisines/{quote(cuisine_slug, safe='-')}"
    elif area_slug:
        base = f"{WEB_BASE}/{cc}/{lang}/areas/{quote(area_slug, safe='-')}"
    else:
        base = f"{WEB_BASE}/{cc}/{lang}"
    return f"{base}?page={page}" if page > 1 else base


def extract_rsc_text(html: str) -> str:
    """Decode and concatenate Next.js ``self.__next_f.push`` RSC string chunks."""
    chunks: list[str] = []
    for raw in _RSC_PUSH_RE.findall(html or ""):
        try:
            chunks.append(json.loads(f'"{raw}"'))
        except ValueError:
            chunks.append(raw)
    return "\n".join(chunks)


def _balanced_json_object(text: str, start: int) -> dict[str, Any] | None:
    """Parse a single JSON object starting at ``text[start] == '{'``."""
    if start < 0 or start >= len(text) or text[start] != "{":
        return None
    depth = 0
    in_string = False
    escaped = False
    for idx in range(start, len(text)):
        ch = text[idx]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    obj = json.loads(text[start : idx + 1])
                except ValueError:
                    return None
                return obj if isinstance(obj, dict) else None
    return None


def _extract_jsonld(html: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for raw in _JSONLD_RE.findall(html or ""):
        try:
            parsed = json.loads(raw)
        except ValueError:
            continue
        if isinstance(parsed, dict):
            out.append(parsed)
        elif isinstance(parsed, list):
            out.extend(item for item in parsed if isinstance(item, dict))
    return out


def _extract_href_map(html: str) -> dict[str, str]:
    links: dict[str, str] = {}
    for mid, path in _CARD_HREF_RE.findall(html or ""):
        links.setdefault(mid, f"{WEB_BASE}{path}")
    for path, mid in _CARD_HREF_ALT_RE.findall(html or ""):
        links.setdefault(mid, f"{WEB_BASE}{path}")
    return links


def parse_list_page(html: str, *, market: str = "SG") -> list[dict[str, Any]]:
    """Parse merchant rows from a Grab Dine Out area/cuisine/home HTML page."""
    rsc = extract_rsc_text(html)
    hrefs = _extract_href_map(html)
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()

    for match in _MERCHANT_START_RE.finditer(rsc):
        obj = _balanced_json_object(rsc, match.start(1))
        if not obj:
            continue
        mid = str(obj.get("id") or "")
        if not mid or mid in seen:
            continue
        seen.add(mid)
        if mid in hrefs:
            obj = {**obj, "_url": hrefs[mid]}
        obj["_market"] = market.upper()
        rows.append(obj)

    # Fallback: pick up any JSON-LD ItemList entries missing from RSC.
    for ld in _extract_jsonld(html):
        if ld.get("@type") != "ItemList":
            continue
        for elem in ld.get("itemListElement") or []:
            if not isinstance(elem, dict):
                continue
            url = elem.get("url")
            mid = restaurant_id(url)
            if not mid or mid in seen:
                continue
            seen.add(mid)
            rows.append({
                "id": mid,
                "name": html_lib.unescape(str(elem.get("name") or "")).strip(),
                "_url": restaurant_url(url),
                "_market": market.upper(),
            })
    return rows


def _find_key_object(rsc: str, key: str) -> Any:
    needle = f'"{key}":'
    pos = rsc.find(needle)
    while pos >= 0:
        val_start = pos + len(needle)
        while val_start < len(rsc) and rsc[val_start] in " \t\r\n":
            val_start += 1
        if val_start < len(rsc) and rsc[val_start] == "{":
            obj = _balanced_json_object(rsc, val_start)
            if obj is not None:
                return obj
        elif val_start < len(rsc) and rsc[val_start] == "[":
            depth = 0
            in_str = False
            esc = False
            for idx in range(val_start, len(rsc)):
                ch = rsc[idx]
                if in_str:
                    if esc:
                        esc = False
                    elif ch == "\\":
                        esc = True
                    elif ch == '"':
                        in_str = False
                    continue
                if ch == '"':
                    in_str = True
                elif ch == "[":
                    depth += 1
                elif ch == "]":
                    depth -= 1
                    if depth == 0:
                        try:
                            return json.loads(rsc[val_start : idx + 1])
                        except ValueError:
                            break
        pos = rsc.find(needle, pos + len(needle))
    return None


def parse_detail_page(html: str, url: str) -> dict[str, Any]:
    """Parse structured restaurant data from a Grab Dine Out detail HTML page."""
    rsc = extract_rsc_text(html)
    result: dict[str, Any] = {"url": restaurant_url(url) or url, "id": restaurant_id(url)}

    for ld in _extract_jsonld(html):
        if ld.get("@type") == "Restaurant":
            result["schema"] = ld
            break

    menu_info = _find_key_object(rsc, "menu_info")
    if isinstance(menu_info, dict):
        result["menu_info"] = menu_info
    else:
        dineout_menus = _find_key_object(rsc, "dineOutMenus")
        if isinstance(dineout_menus, list):
            result["menu_info"] = {"dineOutMenus": dineout_menus}

    display_photos = _find_key_object(rsc, "display_photos")
    if isinstance(display_photos, list):
        result["display_photos"] = display_photos

    opening_hours = _find_key_object(rsc, "opening_hours")
    if isinstance(opening_hours, dict):
        result["opening_hours"] = opening_hours

    vouchers = _find_key_object(rsc, "voucher_details")
    if isinstance(vouchers, list):
        result["voucher_details"] = vouchers

    # Reviews object contains a nested "reviews" array.
    needle = '"reviews":{"title":'
    pos = rsc.find(needle)
    if pos >= 0:
        rev_obj = _balanced_json_object(rsc, pos + len('"reviews":'))
        if isinstance(rev_obj, dict) and isinstance(rev_obj.get("reviews"), list):
            result["reviews"] = rev_obj["reviews"]

    latlng = _find_key_object(rsc, "latlng")
    if isinstance(latlng, dict):
        result["latlng"] = latlng

    chope_match = re.search(r'"chope_merchant_id":"([^"]+)"', rsc)
    if chope_match:
        result["chope_merchant_id"] = chope_match.group(1)

    deals_title = re.search(r'"deals_summary_title":"([^"]+)"', rsc)
    if deals_title:
        result["deals_summary_title"] = deals_title.group(1).strip()

    return result


def extract_next_redirect(html: str) -> str | None:
    """Return the validated canonical Grab Dine Out URL from a Next.js ``NEXT_REDIRECT`` marker."""
    match = _NEXT_REDIRECT_RE.search(html or "")
    if not match:
        return None
    return restaurant_url(match.group(1))


def get_html(url: str, opener=None, *, lang: str = "en") -> str:
    """Fetch a public Grab Dine Out HTML page using the shared paced reader."""
    req = Request(url, headers={
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": _ACCEPT_LANGUAGE.get(lang, _ACCEPT_LANGUAGE["en"]),
        "User-Agent": "Mozilla/5.0",
    })
    raw = (opener or _default_open)(req, _TIMEOUT)
    text = raw.decode("utf-8", errors="replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
    # Only reject anti-bot HTML when we expect JSON; here we verify it's not a WAF challenge page.
    if "<title>Just a moment" in text or "cf-browser-verification" in text or "awsWafCookie" in text:
        reject_html(text.encode("utf-8", errors="replace"), url, "Grab Dine Out", provider="grab_dineout", record_refusal=opener is None)
    return text


def fetch_list(
    market: str,
    *,
    area_slug: str | None = None,
    cuisine_slug: str | None = None,
    page: int = 1,
    lang: str = "en",
    opener=None,
) -> list[dict[str, Any]]:
    url = list_url(market, area_slug=area_slug, cuisine_slug=cuisine_slug, page=page, lang=lang)
    return parse_list_page(get_html(url, opener=opener, lang=lang), market=market)


def find_places(market: str, name: str, *, lang: str = "en", opener=None) -> list[dict[str, Any]]:
    """What the site finds by this name, each branch of a chain as its own row with its address and position."""
    page = get_html(list_url(market, lang=lang, name=name), opener=opener, lang=lang)
    text, links, found = extract_rsc_text(page), _extract_href_map(page), {}
    for match in re.finditer(r'\{"merchant_id":"', text):
        place = _balanced_json_object(text, match.start()) or {}
        for one in (place, *(place.get("branch_merchants") or ())):
            ident = str(one.get("merchant_id") or "")
            if not re.fullmatch(r"\d+-[A-Z0-9]+", ident) or ident in found:
                continue
            reviews, photos = one.get("reviews") or {}, one.get("display_photos") or [None]
            found[ident] = {
                "id": ident, "name": one.get("name"), "cuisine": ", ".join(one.get("cuisine") or ()), "rating": reviews.get("rating"),
                "voteCount": reviews.get("voteCount"), "imageUrl": photos[0], "latlng": one.get("latlng"),
                "address": (one.get("address") or {}).get("full_address"),
                "chope_merchant_id": (one.get("reservation_info") or {}).get("chope_merchant_id"), "_market": market.upper(),
                # The site finds a place by its number and corrects the words before it.
                "_url": links.get(ident) or f"{WEB_BASE}/{market.lower()}/{lang}/restaurants/restaurant--{ident}"}
    return list(found.values())


def fetch_detail(url: str, opener=None, *, locale: str | None = None) -> dict[str, Any]:
    target = restaurant_url(url, locale=locale)
    if not target:
        raise ValueError(f"Unsupported Grab Dine Out URL: {url}")
    match = _PATH_FULL_RE.match(urlsplit(target).path)
    lang = match.group(2) if match else "en"
    page_html = get_html(target, opener=opener, lang=lang)
    redirect_url = extract_next_redirect(page_html)
    if redirect_url and redirect_url != target:
        target = redirect_url
        page_html = get_html(target, opener=opener, lang=lang)
    return parse_detail_page(page_html, target)

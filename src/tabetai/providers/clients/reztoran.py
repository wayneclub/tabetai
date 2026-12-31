"""Pure-HTTP client and parsers for Reztoran (``www.reztoran.com`` and ``widget.reztoran.com``).

Read-only: fetches the consumer directory, restaurant detail pages, ordering
menus (``siparisal``), booking widget metadata (``rezervasyonal``), and live
availability JSON. Never submits, modifies, or cancels reservations.
"""

from __future__ import annotations

import html as html_lib
from datetime import datetime
import json
import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
import urllib.request
from zoneinfo import ZoneInfo

from tabetai.providers.clients import listing
from tabetai.providers.transport import reading, web
from tabetai.providers.transport.disk_cache import DiskCache
from tabetai.providers.transport.reading import Opener

PROVIDER = "reztoran"
ORIGIN_URL = "https://www.reztoran.com"
WIDGET_ORIGIN_URL = "https://widget.reztoran.com"
DIRECTORY_URL = f"{ORIGIN_URL}/restoranlar"
HOSTS = frozenset({"www.reztoran.com", "reztoran.com", "widget.reztoran.com"})
DIRECTORY_HOSTS = frozenset({"www.reztoran.com", "reztoran.com"})
WIDGET_HOSTS = frozenset({"widget.reztoran.com"})
IMAGE_HOSTS = ("www.reztoran.com", "imagedelivery.net")

# Languages supported by widget.reztoran.com (`?lang=<code>`).
SUPPORTED_WIDGET_LOCALES = ("tr", "en", "de", "nl", "es")
LOCALE_MAP = {
    "tr": "tr", "tr-tr": "tr",
    "en": "en", "en-us": "en", "en-gb": "en",
    "de": "de", "de-de": "de", "de-at": "de", "de-ch": "de",
    "nl": "nl", "nl-nl": "nl", "nl-be": "nl",
    "es": "es", "es-es": "es",
    "fr": "en", "fr-fr": "en",
    "it": "en", "it-it": "en",
    "tw": "en", "zh-tw": "en", "zh-hant": "en", "zh-hk": "en",
    "cn": "en", "zh-cn": "en", "zh-hans": "en",
    "ja": "en", "ja-jp": "en",
    "ko": "en", "ko-kr": "en",
}

COUNTRY_PARAMS = {
    "TR": "tuerkiye",
    "NL": "hollanda",
    "ES": "ispanya",
}

# Maps common user/Tabetai city names to Reztoran's `sehir` query values.
CITY_PARAMS = {
    "istanbul": "istanbul", "i̇stanbul": "istanbul", "伊斯坦堡": "istanbul", "伊斯坦布尔": "istanbul",
    "ankara": "ankara", "安卡拉": "ankara",
    "bursa": "bursa", "布爾薩": "bursa",
    "mersin": "mersin",
    "mugla": "mugla", "muğla": "mugla", "bodrum": "mugla", "marmaris": "mugla", "fethiye": "mugla",
    "nevsehir": "nevsehir", "nevşehir": "nevsehir", "cappadocia": "nevsehir", "kapadokya": "nevsehir",
    "izmir": "izmir", "i̇zmir": "izmir", "伊茲密爾": "izmir",
    "kocaeli": "kocaeli",
    "amsterdam": "amsterdam", "阿姆斯特丹": "amsterdam",
    "barcelona": "barcelona", "巴塞隆納": "barcelona", "巴塞罗那": "barcelona",
}

CITY_MARKETS = {
    "istanbul": ("TR", "Europe/Istanbul"),
    "ankara": ("TR", "Europe/Istanbul"),
    "bursa": ("TR", "Europe/Istanbul"),
    "mersin": ("TR", "Europe/Istanbul"),
    "mugla": ("TR", "Europe/Istanbul"),
    "nevsehir": ("TR", "Europe/Istanbul"),
    "izmir": ("TR", "Europe/Istanbul"),
    "kocaeli": ("TR", "Europe/Istanbul"),
    "amsterdam": ("NL", "Europe/Amsterdam"),
    "barcelona": ("ES", "Europe/Madrid"),
}

MARKET_TIMEZONES = {
    "TR": "Europe/Istanbul",
    "NL": "Europe/Amsterdam",
    "ES": "Europe/Madrid",
}

# Maps common district aliases to Reztoran's `semt` query values.
DISTRICT_PARAMS = {
    "karakoy": "beyoglu", "karaköy": "beyoglu", "karakoey": "beyoglu",
    "beyoglu": "beyoglu", "beyoğlu": "beyoglu",
    "besiktas": "besiktas", "beşiktaş": "besiktas",
    "sariyer": "sariyer", "sarıyer": "sariyer",
    "bebek": "besiktas",
    "kadikoy": "kadikoey", "kadıköy": "kadikoey", "kadikoey": "kadikoey",
    "atasehir": "atasehir", "ataşehir": "atasehir",
    "bakirkoy": "bakirkoey", "bakırköy": "bakirkoey", "bakirkoey": "bakirkoey",
    "nisantasi": "sisli", "nişantaşı": "sisli",
    "sisli": "sisli", "şişli": "sisli",
    "fatih": "fatih",
    "uskudar": "ueskuedar", "üsküdar": "ueskuedar",
    "taksim": "beyoglu",
    "galata": "beyoglu",
    "kurucesme": "besiktas", "kuruçeşme": "besiktas",
    "etiler": "besiktas",
    "ortakoy": "besiktas", "ortaköy": "besiktas",
}

# Maps English/Turkish/Chinese cuisine terms to Reztoran's `mutfak` slugs.
CUISINE_PARAMS = {
    "turkish": "turk-mutfagi", "türk": "turk-mutfagi", "turk": "turk-mutfagi", "土耳其": "turk-mutfagi",
    "ottoman": "osmanli-mutfagi", "osmanli": "osmanli-mutfagi", "osmanlı": "osmanli-mutfagi", "鄂圖曼": "osmanli-mutfagi",
    "kebab": "kebap", "kebap": "kebap", "ocakbasi": "kebap", "ocakbaşı": "kebap", "烤肉": "kebap", "土耳其烤肉": "kebap",
    "meat": "et", "steak": "et", "steakhouse": "et", "et": "et", "牛排": "et", "肉": "et",
    "seafood": "balik-ve-deniz-urunleri", "fish": "balik-ve-deniz-urunleri", "balik": "balik-ve-deniz-urunleri", "balık": "balik-ve-deniz-urunleri", "海鮮": "balik-ve-deniz-urunleri",
    "mediterranean": "akdeniz-mutfagi", "akdeniz": "akdeniz-mutfagi", "地中海": "akdeniz-mutfagi",
    "aegean": "ege-mutfagi", "ege": "ege-mutfagi",
    "asian": "asya-mutfagi", "asya": "asya-mutfagi", "亞洲": "asya-mutfagi",
    "far east": "uzak-dogu-mutfagi", "japanese": "uzak-dogu-mutfagi", "japon": "uzak-dogu-mutfagi", "日本料理": "uzak-dogu-mutfagi",
    "sushi": "sushi", "壽司": "sushi",
    "indian": "hint-mutfagi", "hint": "hint-mutfagi", "印度": "hint-mutfagi",
    "spanish": "ispanyol-mutfagi", "ispanyol": "ispanyol-mutfagi", "西班牙": "ispanyol-mutfagi",
    "italian": "italyan", "italyan": "italyan", "義大利": "italyan",
    "pasta": "makarna", "makarna": "makarna", "義大利麵": "makarna",
    "bistro": "bistro",
    "brunch": "brunch", "早午餐": "brunch",
    "burger": "burger", "漢堡": "burger",
    "pizza": "pizza", "披薩": "pizza",
    "vegan": "vegan", "素食": "vegan",
    "vegetarian": "vejetaryen", "vejetaryen": "vejetaryen", "蔬食": "vejetaryen",
    "meyhane": "meyhane",
    "meze": "meze", "lahmacun": "lahmacun", "salad": "salata", "salata": "salata",
    "street food": "sokak-lezzetleri", "sokak": "sokak-lezzetleri",
    "coffee": "kahve", "cafe": "kahve", "kahve": "kahve", "咖啡": "kahve",
    "fine dining": "fine-dining", "fine-dining": "fine-dining",
    "world": "dunya-mutfagi", "international": "dunya-mutfagi",
    "home cooking": "ev-yemekleri", "ev yemekleri": "ev-yemekleri",
    "chocolate": "cikolata", "cikolata": "cikolata", "çikolata": "cikolata",
    "ethnic": "ethnic",
}

SORT_PARAMS = {
    "price_asc": "fiyat-artan",
    "fiyat-artan": "fiyat-artan",
    "price-asc": "fiyat-artan",
    "price_low": "fiyat-artan",
    "price_desc": "fiyat-azalan",
    "fiyat-azalan": "fiyat-azalan",
    "price-desc": "fiyat-azalan",
    "price_high": "fiyat-azalan",
    "reviews": "yorum-cok",
    "review_count": "yorum-cok",
    "popular": "yorum-cok",
    "yorum-cok": "yorum-cok",
    "reviews_desc": "yorum-cok",
    "reviews_asc": "yorum-az",
    "yorum-az": "yorum-az",
}

_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_SLUG_PATH_RE = re.compile(r"^/restoranlar/([a-z0-9-]+)(?:/sss)?/?$")
_TAG_RE = re.compile(r"<[^>]+>")
_SCRIPT_STYLE_RE = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.S | re.I)
_GALLERY_ARRAY_RE = re.compile(r"var\s+urller\s*=\s*(\[[^\]]*\])\s*;", re.S)
_GOOGLE_COORD_RE = re.compile(r"maps\.google\.com/maps\?q=([+-]?\d+(?:\.\d+)?),\s*([+-]?\d+(?:\.\d+)?)")
_GOOGLE_CID_RE = re.compile(r"https://maps\.google\.com/\?cid=\d+[^\"'\s<>]*")
_WIDGET_BOOKING_RE = re.compile(r"https://widget\.reztoran\.com/rezervasyonal/[^\"'\s<>]+")
_WIDGET_ORDER_RE = re.compile(r"https://widget\.reztoran\.com/siparisal/[^\"'\s<>]+")
_API_AVAIL_RE = re.compile(r"apiAvailability\s*:\s*'([^']+)'")
_NUMBER_INT_RE = re.compile(r"(\d+)")
_PRICE_AMOUNT_RE = re.compile(r"(\d[\d.,]*)\s*(TL|₺|EUR|€|USD|\$|GBP|£)", re.I)
_MEAL_WINDOWS = {
    "breakfast": (0, 11 * 60 + 30),
    "brunch": (10 * 60, 15 * 60),
    "lunch": (11 * 60, 16 * 60),
    "dinner": (16 * 60, 24 * 60),
}
_DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
}
_CACHE = DiskCache("answers")


def widget_locale(locale: str | None) -> str:
    """Map a Tabetai locale to one of Reztoran widget's five supported languages."""
    raw = (locale or "tr").strip().lower().replace("_", "-")
    return LOCALE_MAP.get(raw, LOCALE_MAP.get(raw.split("-", 1)[0], "en"))


def _owns_directory_host(host: str) -> bool:
    return host.lower() in DIRECTORY_HOSTS


def _owns_image_host(host: str) -> bool:
    low = host.lower()
    return any(low == h or low.endswith("." + h) for h in IMAGE_HOSTS)


def slug_of(value: str | None) -> str | None:
    """Extract a restaurant slug from a bare slug, path, or ``www.reztoran.com`` URL."""
    return listing.place_id(
        value,
        bare=lambda text: bool(_SLUG_RE.fullmatch(text)),
        path=_SLUG_PATH_RE.fullmatch,
        owns=_owns_directory_host,
    )


def is_widget_url(value: str | None, *, kind: str = "rezervasyonal") -> bool:
    """Return True if ``value`` is a safe HTTPS ``widget.reztoran.com/<kind>/...`` URL."""
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        parts = urlsplit(value.strip())
    except ValueError:
        return False
    return (
        parts.scheme == "https"
        and not parts.username
        and not parts.password
        and (parts.hostname or "").lower() in WIDGET_HOSTS
        and parts.path.startswith(f"/{kind}/")
    )


def restaurant_url(slug: str) -> str:
    return f"{DIRECTORY_URL}/{slug}"


def photo_url(value: str | None) -> str | None:
    """Normalize a relative ``/media/...`` path or CDN URL onto an allowed image host."""
    if not isinstance(value, str) or not (raw := value.strip()):
        return None
    if raw.startswith("/"):
        raw = urljoin(ORIGIN_URL, raw)
    return listing.photo(raw, _owns_image_host)


def with_query_param(url: str, key: str, value: str) -> str:
    """Set or replace query parameter ``key`` on ``url``."""
    parts = urlsplit(html_lib.unescape(url.strip()))
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != key]
    query.append((key, value))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


def _clean_text(raw: str | None) -> str:
    if not raw:
        return ""
    stripped = _TAG_RE.sub(" ", html_lib.unescape(raw))
    return " ".join(stripped.split())


def _parse_reviews_count(raw: str | None) -> int | None:
    if not raw:
        return None
    # Turkish formatting uses `.` as thousands separator (e.g. `4.824`).
    digits = re.sub(r"[^\d]", "", html_lib.unescape(raw))
    return int(digits) if digits else None


def _parse_price_level(symbol_text: str | None) -> int | None:
    if not symbol_text:
        return None
    cleaned = html_lib.unescape(symbol_text)
    count = sum(1 for ch in cleaned if ch in "₺€$£")
    return count if 1 <= count <= 4 else None


def resolve_city(area: str | None) -> str | None:
    if not area:
        return None
    low = area.strip().casefold()
    for alias, slug in CITY_PARAMS.items():
        if alias in low:
            return slug
    return None


def resolve_district(area: str | None) -> str | None:
    if not area:
        return None
    low = area.strip().casefold()
    for alias, slug in DISTRICT_PARAMS.items():
        if alias in low:
            return slug
    return None


def resolve_cuisine(genre: str | None) -> str | None:
    if not genre:
        return None
    low = genre.strip().casefold()
    if low in CUISINE_PARAMS:
        return CUISINE_PARAMS[low]
    for alias, slug in CUISINE_PARAMS.items():
        if alias in low:
            return slug
    return None


def timezone_for(market: str | None = None, area: str | None = None) -> str:
    city = resolve_city(area)
    if city and city in CITY_MARKETS:
        return CITY_MARKETS[city][1]
    return MARKET_TIMEZONES.get((market or "TR").upper(), "Europe/Istanbul")


def market_for_city(area: str | None, fallback: str = "TR") -> str:
    city = resolve_city(area)
    if city and city in CITY_MARKETS:
        return CITY_MARKETS[city][0]
    return (fallback or "TR").upper()


def parse_directory(page_html: str) -> list[dict[str, Any]]:
    """Parse ``<div class="skart">`` restaurant cards from ``/restoranlar`` HTML."""
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    parts = page_html.split('<div class="skart">')
    for chunk in parts[1:]:
        slug_match = re.search(r'href="/restoranlar/([a-z0-9-]+)"', chunk)
        if not slug_match:
            continue
        slug = slug_match.group(1)
        if slug in seen:
            continue
        seen.add(slug)

        name_m = re.search(r'class="skart-ad">(.*?)</div>', chunk, re.S)
        name = _clean_text(name_m.group(1)) if name_m else ""
        if not name:
            continue

        img_m = re.search(r'class="skart-gorsel">.*?<img[^>]+src="([^"]+)"', chunk, re.S)
        cover = photo_url(html_lib.unescape(img_m.group(1))) if img_m else None

        price_m = re.search(r'class="skart-fiyat">(.*?)</div>', chunk, re.S)
        price_text = _clean_text(price_m.group(1)) if price_m else None
        price_level = _parse_price_level(price_text)

        meta_m = re.search(r'class="skart-meta">(.*?)</div>', chunk, re.S)
        meta_text = _clean_text(meta_m.group(1)) if meta_m else ""
        district, cuisine = "", ""
        if "·" in meta_text:
            left, right = meta_text.split("·", 1)
            district, cuisine = left.strip(), right.strip()
        else:
            district = meta_text

        rating_m = re.search(r'class="puan-g">G</b>\s*<b>([\d.,]+)</b>[^(]*\(([\d.,]+)\)', chunk, re.S)
        score = listing.rating(rating_m.group(1).replace(",", ".")) if rating_m else None
        reviews = _parse_reviews_count(rating_m.group(2)) if rating_m else None

        desc_m = re.search(r'class="skart-aciklama">(.*?)</div>', chunk, re.S)
        description = _clean_text(desc_m.group(1)) if desc_m else None

        book_m = _WIDGET_BOOKING_RE.search(chunk)
        order_m = _WIDGET_ORDER_RE.search(chunk)
        has_card = "rozet-rkart" in chunk
        services: list[str] = []
        if book_m:
            services.append("reservation")
        if order_m:
            services.append("order")
        if "/etkinlik/" in chunk:
            services.append("event")

        area_genre = " / ".join(p for p in (district, cuisine) if p) or None
        rows.append({
            "id": slug,
            "name": name,
            "url": restaurant_url(slug),
            "provider": PROVIDER,
            "source_name": "Reztoran",
            "area": district or None,
            "district": district or None,
            "cuisine": cuisine or None,
            "genre": cuisine or None,
            "area_genre": area_genre,
            "price_level": price_level,
            "price_text": price_text,
            "rating": score,
            "reviews": reviews,
            "rating_origin": "google_maps" if score is not None else None,
            "photo_url": cover,
            "hero_photo_urls": [cover] if cover else [],
            "description": description,
            "booking_url": html_lib.unescape(book_m.group(0)) if book_m else None,
            "menu_url": html_lib.unescape(order_m.group(0)) if order_m else None,
            "has_reztoran_card": has_card,
            "services": services,
        })
    return rows


def parse_detail(page_html: str, slug: str) -> dict[str, Any]:
    """Parse a ``/restoranlar/<slug>`` detail page into normalized venue fields."""
    name_m = re.search(r'<h1 class="detay-ad">(.*?)</h1>', page_html, re.S)
    name = _clean_text(name_m.group(1)) if name_m else ""

    # Badges line: district · cuisines · price symbols
    badges_m = re.search(r'<div class="detay-rozetler">(.*?)</div>', page_html, re.S)
    district, cuisine, price_text, price_level = None, None, None, None
    has_card = "rozet-rkart" in (badges_m.group(1) if badges_m else "")
    is_open = None
    if badges_m:
        bhtml = badges_m.group(1)
        if "rozet-kapali" in bhtml:
            is_open = False
        elif "rozet-acik" in bhtml:
            is_open = True
        # Only plain `<span>` tags (no badge `class=...`) hold district, cuisine, and price tier.
        plain = [_clean_text(s) for s in re.findall(r"<span>(.*?)</span>", bhtml, re.S)]
        plain = [s for s in plain if s]
        for item in plain:
            lvl = _parse_price_level(item)
            if lvl and not price_text and set(item) <= set("₺€$£ "):
                price_text = item
                price_level = lvl
            elif not district:
                district = item
            elif not cuisine:
                cuisine = item

    # Rating (Google badge shown by Reztoran)
    rating_m = re.search(
        r'class="g-harf">G</span>\s*<b>([\d.,]+)</b>.*?class="yorum">\s*([\d.,]+)',
        page_html,
        re.S,
    )
    score = listing.rating(rating_m.group(1).replace(",", ".")) if rating_m else None
    reviews = _parse_reviews_count(rating_m.group(2)) if rating_m else None

    # Awards
    awards = list(dict.fromkeys(
        _clean_text(a) for a in re.findall(r'class="odul-metin">(.*?)</span>', page_html, re.S) if _clean_text(a)
    ))

    # Gallery photos from `var urller = [...]`
    photos: list[str] = []
    gal_m = _GALLERY_ARRAY_RE.search(page_html)
    if gal_m:
        try:
            raw_list = json.loads(gal_m.group(1))
            if isinstance(raw_list, list):
                for entry in raw_list:
                    u = photo_url(entry)
                    if u and u not in photos:
                        photos.append(u)
        except json.JSONDecodeError:
            pass
    if not photos:
        for img_src in re.findall(r'class="detay-galeri[^"]*"[^>]*>.*?<img[^>]+src="([^"]+)"', page_html, re.S):
            u = photo_url(html_lib.unescape(img_src))
            if u and u not in photos:
                photos.append(u)

    # Description (Hakkında)
    desc_m = re.search(r'<div class="detay-hakkinda">(.*?)</div>', page_html, re.S)
    description = _clean_text(desc_m.group(1)) if desc_m else None

    # FAQs
    faqs: list[dict[str, str]] = []
    for summary, answer in re.findall(
        r'<details class="sss-oge"[^>]*>\s*<summary>(.*?)</summary>\s*<p>(.*?)</p>',
        page_html,
        re.S,
    ):
        q, a = _clean_text(summary), _clean_text(answer)
        if q and a:
            faqs.append({"question": q, "answer": a})

    # Quick info: address, hours, website
    addr_m = re.search(r'class="satir-adres">(.*?)</div>', page_html, re.S)
    address = _clean_text(addr_m.group(1)).lstrip("📍").strip() if addr_m else None

    hours_m = re.search(r'class="satir-saat">(.*?)</div>', page_html, re.S)
    today = re.search(r"\d{1,2}:\d{2}\s*[–-]\s*\d{1,2}:\d{2}", _clean_text(hours_m.group(1))) if hours_m else None

    web_m = re.search(r'class="satir-web">.*?<a[^>]+href="([^"]+)"', page_html, re.S)
    website = html_lib.unescape(web_m.group(1)) if web_m else None

    coord_m = _GOOGLE_COORD_RE.search(page_html)
    geo = listing.point(coord_m.group(1), coord_m.group(2)) if coord_m else None

    cid_m = _GOOGLE_CID_RE.search(page_html)
    gmaps_url = html_lib.unescape(cid_m.group(0)) if cid_m else None

    book_m = _WIDGET_BOOKING_RE.search(page_html)
    order_m = _WIDGET_ORDER_RE.search(page_html)

    cuisines = [c.strip() for c in cuisine.split(",") if c.strip()] if cuisine else []
    area_genre = " / ".join(p for p in (district, cuisine) if p) or None

    return {
        "id": slug,
        "name": name,
        "url": restaurant_url(slug),
        "provider": PROVIDER,
        "source_name": "Reztoran",
        "area": district,
        "district": district,
        "cuisine": cuisine,
        "genre": cuisine,
        "cuisines": cuisines,
        "area_genre": area_genre,
        "price_level": price_level,
        "price_text": price_text,
        "rating": score,
        "reviews": reviews,
        "rating_origin": "google_maps" if score is not None else None,
        "awards": awards,
        "photo_url": photos[0] if photos else None,
        "hero_photo_urls": photos,
        "photos": photos,
        "description": description,
        "faqs": faqs,
        "address": address,
        "some_hours": f"{datetime.now(ZoneInfo('Europe/Istanbul')):%A}: {today.group(0)}" if today else None,  # of today only
        "website": website,
        "official_url": website,
        "geo": geo,
        "google_maps_url": gmaps_url,
        "booking_url": html_lib.unescape(book_m.group(0)) if book_m else None,
        "menu_url": html_lib.unescape(order_m.group(0)) if order_m else None,
        "has_reztoran_card": has_card,
        "is_open_now": is_open,
    }


def parse_widget_page(page_html: str) -> dict[str, Any]:
    """Parse API endpoint, party-size limits, languages, and JSON-LD address from ``rezervasyonal``."""
    api_m = _API_AVAIL_RE.search(page_html)
    api_url = api_m.group(1).replace("\\/", "/") if api_m else None

    kisi_min_m = re.search(r"kisiMin\s*:\s*(\d+)", page_html)
    kisi_max_m = re.search(r"kisiMax\s*:\s*(\d+)", page_html)
    max_gun_m = re.search(r"maxGun\s*:\s*(\d+)", page_html)
    merchant_m = re.search(r"merchantId\s*:\s*(\d+)", page_html)

    langs = list(dict.fromkeys(
        code for code in re.findall(r"[?&]lang=([a-z]{2})\b", html_lib.unescape(page_html))
    ))

    name = None
    address = None
    city = None
    country = None
    website = None
    for block in re.findall(r'<script[^>]+type="application/ld\+json"[^>]*>(.*?)</script>', page_html, re.S):
        try:
            data = json.loads(block)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and data.get("@type") == "Restaurant":
            name = data.get("name") or name
            website = data.get("url") or website
            addr = data.get("address")
            if isinstance(addr, dict):
                address = addr.get("streetAddress") or address
                city = addr.get("addressRegion") or addr.get("addressLocality") or city
                country = addr.get("addressCountry") or country

    return {
        "api_availability": api_url,
        "merchant_id": int(merchant_m.group(1)) if merchant_m else None,
        "min_kisi": int(kisi_min_m.group(1)) if kisi_min_m else None,
        "max_kisi": int(kisi_max_m.group(1)) if kisi_max_m else None,
        "max_gun": int(max_gun_m.group(1)) if max_gun_m else None,
        "languages": langs or list(SUPPORTED_WIDGET_LOCALES),
        "name": name,
        "address": address,
        "city": city,
        "country": country,
        "website": website,
    }


def _parse_menu_price(raw_price: str | None) -> tuple[float | None, str | None]:
    if not raw_price: return None,None
    text=html_lib.unescape(raw_price).strip()
    # Reject ranges/qualifiers rather than interpreting only the first amount.
    match=re.fullmatch(r"(?:(TL|₺|EUR|€|USD|\$|GBP|£)\s*)?(\d[\d.,]*)\s*(TL|₺|EUR|€|USD|\$|GBP|£)?",text,re.I)
    if not match or bool(match[1])==bool(match[3]): return None,None
    raw,cur=match[2],(match[1] or match[3]).upper()
    if "," in raw and "." in raw:
        decimal="," if raw.rfind(",")>raw.rfind(".") else "."
        raw=raw.replace("." if decimal=="," else ",","").replace(decimal,".")
    elif re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+",raw): raw=re.sub(r"[.,]","",raw)
    elif "," in raw: raw=raw.replace(",",".")
    try: amount=float(raw)
    except ValueError: return None,None
    # Keep ambiguous printed symbols in price_text, not an assumed currency.
    currency={"TL":"TRY","₺":"TRY","€":"EUR","EUR":"EUR","USD":"USD","GBP":"GBP"}.get(cur)
    return amount,currency


def parse_menu_page(page_html: str) -> list[dict[str, Any]]:
    """Parse categorized menu items from a ``widget.reztoran.com/siparisal/...`` page."""
    items: list[dict[str, Any]] = []
    # Split at each category heading so every item keeps its own category (live
    # siparisal HTML uses `<h2 class="category-title">` siblings without a
    # wrapper div).
    sections = re.split(r'(?=<h[23][^>]*class="[^"]*category(?:-title)?[^"]*")', page_html)
    for section in sections:
        cat_m = re.search(r'<h[23][^>]*class="[^"]*category(?:-title)?[^"]*"[^>]*>(.*?)</h[23]>', section, re.S)
        category = _clean_text(cat_m.group(1)) if cat_m else None
        for block in re.split(r'(?=<div[^>]+class="[^"]*product-(?:card|item)[^"]*")', section):
            if 'class="product-title"' not in block:
                continue
            title_m = re.search(r'class="product-title"[^>]*>(.*?)</', block, re.S)
            if not title_m:
                continue
            title = _clean_text(title_m.group(1))
            if not title:
                continue
            desc_m = re.search(r'class="product-description"[^>]*>(.*?)</', block, re.S)
            description = _clean_text(desc_m.group(1)) if desc_m else None
            price_m = re.search(r'class="current-price"[^>]*>(.*?)</', block, re.S)
            price_text = _clean_text(price_m.group(1)) if price_m else None
            price_val, currency = _parse_menu_price(price_text)
            img_m = re.search(r'class="product-image"[^>]*>.*?<img[^>]+src="([^"]+)"', block, re.S)
            img_url = photo_url(html_lib.unescape(img_m.group(1))) if img_m else None
            items.append({
                "name": title,
                "name_original":title,
                "category": category,
                "section":category,
                "menu_description": description,
                "description":description,
                "description_original":description,
                "source":"order_menu",
                "channel":"ordering",
                "price_text": price_text,
                "price": price_val,
                "currency": currency,
                "photo_url": img_url,
            })
    return items


def _slot_minutes(time_str: str) -> int | None:
    parts = time_str.strip().split(":")
    if len(parts) < 2:
        return None
    try:
        h, m = int(parts[0]), int(parts[1])
    except ValueError:
        return None
    return h * 60 + m if 0 <= h <= 23 and 0 <= m <= 59 else None


def normalize_availability(
    payload: dict[str, Any],
    *,
    date: str,
    people: int,
    meal: str | None = None,
) -> dict[str, Any]:
    """Normalize ``/v2/api/<enc>/availability`` JSON into Tabetai slot fields."""
    raw_areas = payload.get("areas") if isinstance(payload, dict) else []
    meta = payload.get("ayarlarMeta") if isinstance(payload, dict) and isinstance(payload.get("ayarlarMeta"), dict) else {}
    window = _MEAL_WINDOWS.get((meal or "").strip().lower()) if meal else None

    areas: list[dict[str, Any]] = []
    available_slots: set[str] = set()
    waitlist_active = False

    for area in raw_areas or []:
        if not isinstance(area, dict):
            continue
        is_waitlist = bool(area.get("waitlist_active"))
        waitlist_active = waitlist_active or is_waitlist
        area_slots: list[dict[str, Any]] = []
        area_available: list[str] = []
        for slot in area.get("slots") or []:
            if not isinstance(slot, dict):
                continue
            t = str(slot.get("time") or "").strip()
            if not t:
                continue
            if window:
                mins = _slot_minutes(t)
                if mins is None or not (window[0] <= mins < window[1]):
                    continue
            status = str(slot.get("status") or "").strip().lower()
            area_slots.append({
                "time": t,
                "end_time": slot.get("end_time"),
                "status": status,
            })
            if status == "available":
                area_available.append(t)
                available_slots.add(t)
        areas.append({
            "salon_id": area.get("salon_id"),
            "name": area.get("name"),
            "available_count": len(area_available),
            "waitlist_active": is_waitlist,
            "oturum_suresi": area.get("oturum_suresi"),
            "slots": area_slots,
        })

    sorted_slots = sorted(available_slots)
    return {
        "status": "ok" if payload.get("status") == "ok" or raw_areas is not None else "unknown",
        "date": date,
        "people": people,
        "meal": meal,
        "available": bool(sorted_slots),
        "slots": sorted_slots,
        "slot_count": len(sorted_slots),
        "waitlist_active": waitlist_active,
        "areas": areas,
        "party_limits": {
            "min": meta.get("min_kisi"),
            "max": meta.get("max_kisi"),
            "max_days_ahead": meta.get("max_gun"),
        },
    }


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
    """Apply client-side filtering and sorting to parsed directory rows."""
    kw = listing.folded(keyword)
    cuis = (cuisine or "").strip().casefold()
    out: list[dict[str, Any]] = []
    for row in rows:
        if kw:
            if not any(kw in listing.folded(row.get(k)) for k in ("name", "area", "cuisine", "description")):
                continue
        if cuis:
            target = " ".join(str(row.get(k) or "") for k in ("cuisine", "genre", "description")).casefold()
            if cuis not in target:
                continue
        lvl = row.get("price_level")
        if min_price is not None and isinstance(lvl, int) and lvl < min_price:
            continue
        if max_price is not None and isinstance(lvl, int) and lvl > max_price:
            continue
        if not listing.passes_rating(row, min_rating):
            continue
        out.append(row)

    key = (sort or "").strip().lower()
    if key in ("rating", "highest_rated", "score"):
        out.sort(key=lambda r: (r.get("rating") is not None, r.get("rating") or 0.0, r.get("reviews") or 0), reverse=True)
    elif key in ("reviews", "review_count", "popular", "yorum-cok", "reviews_desc"):
        out.sort(key=lambda r: (r.get("reviews") or 0, r.get("rating") or 0.0), reverse=True)
    elif key in ("reviews_asc", "yorum-az"):
        out.sort(key=lambda r: (r.get("reviews") is None, r.get("reviews") or 0))
    elif key in ("price_asc", "price-asc", "price_low", "fiyat-artan"):
        out.sort(key=lambda r: (r.get("price_level") is None, r.get("price_level") or 99))
    elif key in ("price_desc", "price-desc", "price_high", "fiyat-azalan"):
        out.sort(key=lambda r: (r.get("price_level") is not None, r.get("price_level") or 0), reverse=True)

    if limit is not None and limit > 0:
        out = out[:limit]
    return out


class ReztoranClient:
    """Pure-HTTP Reztoran client backed by ``tabetai.providers.transport.web``."""

    def __init__(self, opener: Opener | None = None, *, cache: DiskCache | None = _CACHE):
        self._opener = opener
        self._cache = cache

    def _get_text(self, url: str, *, ttl: int | None, cache_key: str | None = None, accept: str = "text/html") -> str:
        headers = {**_DEFAULT_HEADERS, "Accept": accept}

        def do_fetch() -> str:
            if self._opener is not None:
                req = urllib.request.Request(url, headers=headers)
                text = reading.send(req, 25.0, self._opener, "Reztoran", 8_000_000).decode("utf-8", errors="replace")
            else:
                text = web.page(url, headers=headers, cache=False, provider=PROVIDER)
            if accept == "application/json":
                reading.reject_html(text.encode("utf-8", errors="replace"), url, "Reztoran", provider=PROVIDER, record_refusal=True)
            return text

        if ttl is None or self._cache is None:
            return do_fetch()
        key = cache_key or f"{PROVIDER}:{url}"
        with web.one_reader(key):
            cached = self._cache.read(key)
            if cached is not None:
                return cached[0]
            fresh = do_fetch()
            self._cache.write(key, fresh, ttl)
            return fresh

    def fetch_directory(
        self,
        *,
        q: str | None = None,
        country: str | None = None,
        city: str | None = None,
        district: str | None = None,
        cuisine: str | None = None,
        price_tiers: list[int] | None = None,
        reztoran_card: bool = False,
        service: str | None = None,
        sort: str | None = None,
    ) -> str:
        params: list[tuple[str, str]] = []
        if q:
            params.append(("q", q.strip()))
        if country:
            params.append(("ulke", country))
        if city:
            params.append(("sehir", city))
        if district:
            params.append(("semt", district))
        if cuisine:
            params.append(("mutfak", cuisine))
        for tier in price_tiers or ():
            if 1 <= int(tier) <= 4:
                params.append(("fiyat", str(int(tier))))
        if reztoran_card:
            params.append(("kart", "reztoran-card"))
        if service in ("rezervasyon", "siparis", "etkinlik"):
            params.append(("hizmet", service))
        if sort and sort in SORT_PARAMS:
            params.append(("sirala", SORT_PARAMS[sort]))
        url = f"{DIRECTORY_URL}?{urlencode(params)}" if params else DIRECTORY_URL
        return self._get_text(url, ttl=reading.LIST_S, cache_key=f"{PROVIDER}:dir:{url}")

    def fetch_detail(self, slug: str) -> str:
        url = restaurant_url(slug)
        return self._get_text(url, ttl=reading.PAGE_S, cache_key=f"{PROVIDER}:detail:{slug}")

    def fetch_widget_page(self, widget_url: str, *, locale: str = "tr") -> str:
        if not is_widget_url(widget_url, kind="rezervasyonal"):
            raise ValueError(f"Not a Reztoran booking widget URL: {widget_url!r}")
        lang = widget_locale(locale)
        url = with_query_param(widget_url, "lang", lang)
        return self._get_text(url, ttl=reading.PAGE_S, cache_key=f"{PROVIDER}:widget:{url}")

    def fetch_menu_page(self, menu_url: str, *, locale: str = "tr") -> str:
        if not is_widget_url(menu_url, kind="siparisal"):
            raise ValueError(f"Not a Reztoran ordering menu URL: {menu_url!r}")
        lang = widget_locale(locale)
        url = with_query_param(menu_url, "lang", lang)
        return self._get_text(url, ttl=reading.PAGE_S, cache_key=f"{PROVIDER}:menu:{url}")

    def fetch_availability(self, api_url: str, *, date: str, people: int) -> dict[str, Any]:
        """Fetch live availability JSON. Never cached."""
        url = f"{api_url}?{urlencode({'tarih': date, 'kisi': int(people)})}"
        raw = self._get_text(url, ttl=None, accept="application/json")
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            reading.reject_html(raw.encode("utf-8", errors="replace"), url, "Reztoran", provider=PROVIDER, record_refusal=True)
            raise ValueError(f"Invalid JSON from Reztoran availability endpoint: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError("Unexpected non-object JSON from Reztoran availability endpoint")
        return data

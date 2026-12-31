"""Read-only OMAKASE (omakase.in) provider: listing search, detail, courses, and booking handoff."""

import html as htmlmod
import json
import os
import re
import urllib.parse
from dataclasses import replace

from tabetai.domain.cuisines import cuisine_id
from tabetai.domain.values import clean_html as _clean
from tabetai.domain.values import join_address
from tabetai.domain.values import utc_now_iso as _utc_now_iso
from tabetai.ports.catalog import SearchQuery, VenueCatalog
from tabetai.providers.geography.tabelog_areas import area_path
from tabetai.providers.transport import web
from tabetai.providers.transport.cooldown import optional

WEB_BASE = "https://omakase.in"
API_BASE = f"{WEB_BASE}/api/v1"
ALLOWED_WEB_HOSTS = {"omakase.in", "www.omakase.in"}
_ID_RE = re.compile(r"/(?:[a-z]{2}/)?r/([a-zA-Z0-9]+)(?:[/?#]|$)")
_RAW_ID_RE = re.compile(r"^[a-z]{2}\d{4,}|^[a-zA-Z0-9]{6,16}$")

# Its region codes, and the prefecture as its list prints it.
_REGIONS = {
    "hokkaido": {"hokkaido": "北海道"},
    "tohoku": {"aomori": "青森県", "iwate": "岩手県", "miyagi": "宮城県", "akita": "秋田県", "yamagata": "山形県", "fukushima": "福島県"},
    "kanto": {"tokyo": "東京都", "kanagawa": "神奈川県", "chiba": "千葉県", "saitama": "埼玉県", "ibaraki": "茨城県", "tochigi": "栃木県",
              "gunma": "群馬県"},
    "chubu": {"aichi": "愛知県", "gifu": "岐阜県", "shizuoka": "静岡県", "niigata": "新潟県", "toyama": "富山県", "ishikawa": "石川県",
              "fukui": "福井県", "yamanashi": "山梨県", "nagano": "長野県"},
    "kansai": {"osaka": "大阪府", "kyoto": "京都府", "hyogo": "兵庫県", "nara": "奈良県", "shiga": "滋賀県", "wakayama": "和歌山県",
               "mie": "三重県"},
    "chugoku": {"hiroshima": "広島県", "okayama": "岡山県", "yamaguchi": "山口県", "tottori": "鳥取県", "shimane": "島根県"},
    "shikoku": {"kagawa": "香川県", "ehime": "愛媛県", "tokushima": "徳島県", "kochi": "高知県"},
    "kyushu": {"fukuoka": "福岡県", "saga": "佐賀県", "nagasaki": "長崎県", "kumamoto": "熊本県", "oita": "大分県", "miyazaki": "宮崎県",
               "kagoshima": "鹿児島県", "okinawa": "沖縄県"},
}
_PREFECTURES = {key: name for names in _REGIONS.values() for key, name in names.items()}

_CUISINES = {
    "sushi": "sushi",
    "tempura": "tempura",
    "ramen": "ramen",
    "soba": "soba",
    "washoku": "japanese",
    "kaiseki": "japanese",
    "kappo": "japanese",
    "kyoto_cuisine": "japanese",
    "shabu": "hotpot",
    "sukiyaki": "hotpot",
    "nabe": "hotpot",
    "izakaya": "izakaya",
    "bar": "izakaya",
    "fugu": "fugu",
    "crab": "kani",
    "yakiniku": "yakiniku",
    "steak": "steak",
    "teppanyaki": "steak",
    "yakitori": "yakitori",
    "italian": "italian",
    "french": "french",
    "spanish": "spanish",
    "chinese": "chinese",
    "wood_fired": "wood_fired",
}

# Counter dining, where a set course by the chef is the usual meal.
_COUNTER = {"omakase", "sushi", "kaiseki", "kappo", "kyoto_cuisine", "tempura", "teppanyaki", "fugu"}
_EVERYDAY = {"ramen", "soba", "izakaya", "bar"}
_SPLURGE = 10_000  # yen a person. Below it nearly nothing on its list fits
_SPLURGE_WORDS = re.compile(r"omakase|おまかせ|無菜單|无菜单|高級|高级|高檔|高档|fine dining|高級料理", re.I)

_ITEM_RE = re.compile(
    r"<div class=['\"]c-restaurant_item['\"]>\s*<a[^>]+href=['\"]([^'\"]+)['\"][^>]*>(.*?)</a>\s*</div>",
    re.S,
)
_TITLE_RE = re.compile(r"<h3 class=['\"]c-restaurant_item_title['\"]>(.*?)</h3>", re.S)
_IMG_RE = re.compile(r"<img[^>]+src=['\"]([^'\"]+)['\"]", re.S)
_META_RE = re.compile(r"<span>(.*?)</span>", re.S)
_LD_JSON_RE = re.compile(r"<script[^>]*type=['\"]application/ld\+json['\"][^>]*>(.*?)</script>", re.S)


class UnsupportedLookupError(ValueError):
    """Raised when its list cannot help this search. Nothing was requested."""

    def __init__(self, message: str, reason: str):
        super().__init__(message)
        self.payload = {"provider": "omakase", "status": "unsupported", "reason": reason, "error": message}


def suits(query: SearchQuery) -> bool:
    """Whether the wish fits a site of expensive set courses. Its page is not asked otherwise."""
    kind = cuisine_id(query.genre)
    if query.spend and query.spend < _SPLURGE or kind in _EVERYDAY:
        return False
    if kind in _COUNTER:
        return True
    wanted = bool(query.spend or _SPLURGE_WORDS.search(query.keyword or ""))
    return wanted and (not kind or kind in _CUISINES)


def restaurant_id(value: str | None) -> str | None:
    """Extract an OMAKASE restaurant slug from a URL or bare slug."""
    if not value:
        return None
    raw = str(value).strip()
    if raw.startswith(("http://", "https://")):
        parts = urllib.parse.urlsplit(raw)
        if parts.scheme != "https" or parts.hostname not in ALLOWED_WEB_HOSTS or parts.username is not None:
            return None
        match = _ID_RE.search(parts.path)
        return match.group(1) if match else None
    if raw.startswith("/"):
        match = _ID_RE.search(raw)
        return match.group(1) if match else None
    return raw if _RAW_ID_RE.match(raw) else None


def booking_link(value: str | None, locale: str = "tw") -> str | None:
    """Return the canonical HTTPS OMAKASE reservation page URL."""
    slug = restaurant_id(value)
    if not slug:
        return None
    prefix = "/en" if str(locale).lower() == "en" else ""
    return f"{WEB_BASE}{prefix}/r/{slug}"


def _fetch(url: str, *, locale: str = "tw", accept: str = "text/html", cache: bool = True) -> str:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in ALLOWED_WEB_HOSTS or parts.username is not None:
        raise ValueError("Only official HTTPS OMAKASE URLs are supported.")
    lang = "en-US,en;q=0.9" if str(locale).lower() == "en" else "ja,en;q=0.8"
    headers = {"Accept": accept, "Accept-Language": lang}
    return web.page(url, headers=headers, cache=cache)


def _prefecture(area: str | None) -> str | None:
    """tokyo for 銀座, 新宿駅 or 東京. A region of its own list stays as it is."""
    return (area_path(area) or "").split("/")[0] or None


def _area_param(area: str | None) -> str | None:
    low = (area or "").strip().lower()
    if low in _REGIONS:
        return low
    place = _prefecture(area)
    return next((region for region, names in _REGIONS.items() if place in names), None)


def _cuisine_param(genre: str | None) -> str | None:
    if not genre:
        return None
    return _CUISINES.get(cuisine_id(genre))


def _parse_listing(page: str, *, locale: str = "tw") -> list[dict]:
    """Parse restaurant cards from OMAKASE's `/r` listing HTML."""
    rows: list[dict] = []
    seen: set[str] = set()
    for href, body in _ITEM_RE.findall(page or ""):
        slug = restaurant_id(href)
        if not slug or slug in seen:
            continue
        seen.add(slug)
        title_m = _TITLE_RE.search(body)
        name = _clean(title_m.group(1)) if title_m else slug
        img_m = _IMG_RE.search(body)
        thumb = urllib.parse.urljoin(WEB_BASE, htmlmod.unescape(img_m.group(1))) if img_m else None
        meta_m = _META_RE.search(body)
        meta_text = _clean(meta_m.group(1)) if meta_m else ""
        genre_label, area_label = (None, None)
        if "/" in meta_text:
            parts = [p.strip() for p in meta_text.split("/", 1)]
            genre_label, area_label = parts[0] or None, parts[1] or None
        elif meta_text:
            area_label = meta_text
        url = booking_link(slug, locale)
        rows.append({
            "provider": "omakase",
            "id": slug,
            "provider_id": f"omakase:{slug}",
            "name": name,
            "url": url,
            "booking_url": url,
            "area": area_label,
            "genre": genre_label,
            "cuisine": genre_label,
            "photo_urls": [thumb] if thumb else [],
        })
    return rows


def _extract_restaurant_ld(page: str) -> dict:
    for raw in _LD_JSON_RE.findall(page or ""):
        try:
            data = json.loads(raw.strip())
        except (ValueError, TypeError):
            continue
        if isinstance(data, dict) and data.get("@type") == "Restaurant":
            return data
    return {}


def _parse_courses(ld: dict) -> list[dict]:
    """Normalize schema.org reservation course offerings, not a-la-carte inventory."""
    def objects(value):
        return value if isinstance(value,list) else [value] if isinstance(value,dict) else []
    courses = []
    def menu_rows(section, category=None, depth=0):
        if depth > 10 or not isinstance(section,dict):
            return
        category = section.get("name") or category
        for item in objects(section.get("hasMenuItem")):
            if not isinstance(item,dict) or not isinstance(item.get("name"),str) or not item["name"].strip():
                continue
            for offer in objects(item.get("offers")) or [{}]:
                if not isinstance(offer,dict):
                    continue
                price, currency = offer.get("price"), offer.get("priceCurrency")
                currency = currency if isinstance(currency,str) and currency.strip() else None
                price_jpy = None
                if currency == "JPY" and type(price) in (int,float,str):
                    try:
                        amount = float(str(price).replace(",", ""))
                        price_jpy = int(amount) if amount.is_integer() and amount >= 0 else None
                    except (TypeError,ValueError,OverflowError):
                        pass
                row = {"name": item["name"].strip(), "description": str(item.get("description") or "").strip() or None,
                       "price_jpy": price_jpy, "currency": currency if isinstance(currency,str) else None}
                if category:
                    row["section"] = category
                if price is not None:
                    row["price_text"] = " ".join(str(part) for part in (price,currency) if part is not None)
                elif offer.get("lowPrice") is not None or offer.get("highPrice") is not None:
                    low, high = offer.get("lowPrice"), offer.get("highPrice")
                    if low is not None: row["price_min"] = low
                    if high is not None: row["price_max"] = high
                    row["price_text"] = " ".join(part for part in (f"{low}–{high}" if low is not None and high is not None else str(low if low is not None else high), currency) if part)
                if isinstance(offer.get("name"),str):
                    row["variant"] = offer["name"]
                if isinstance(offer.get("description"),str):
                    row["notes"] = [offer["description"]]
                if row not in courses:
                    courses.append(row)
        for child in objects(section.get("hasMenuSection")):
            menu_rows(child,category,depth+1)
    for menu in objects(ld.get("hasMenu")):
        menu_rows(menu)
    return courses


def _menu_links(ld):
    menu = ld.get("hasMenu")
    entries = menu if isinstance(menu,list) else [menu]
    urls = []
    for entry in entries:
        url = entry.get("url") if isinstance(entry,dict) else entry
        if not isinstance(url,str):
            continue
        parts = urllib.parse.urlsplit(url)
        if parts.scheme == "https" and parts.hostname and parts.username is None and parts.password is None and url not in urls:
            urls.append(url)
    return urls


def _parse_price_range(text: str | None) -> tuple[int | None, int | None]:
    if not text:
        return None, None
    from tabetai.domain.spend import normalize_price
    spend = normalize_price({"price_range": text}, "JP", provider="omakase")
    return spend.low, spend.high


_ROW_RE = re.compile(r"<th[^>]*>(.*?)</th>\s*<td[^>]*>(.*?)</td>", re.S)
_ROWS = {"seats": ("席数", "seats"), "hours": ("営業時間", "hours"), "closed": ("定休日", "closed"), "children": ("お子様連れ", "children"),
         "payment_methods": ("お支払い方法", "payment"), "non_smoking": ("喫煙の可否", "smoking"), "access": ("最寄り駅", "nearest station"),
         "cancel_policy": ("キャンセルポリシー", "cancellation policy")}


def _parse_table(page: str) -> dict:
    """The shop's own table: seats, hours, closing days, payment, smoking, station and cancellation fees."""
    found = {}
    for label, cell in _ROW_RE.findall(page or ""):
        name = _plain(label).lower()
        key = next((k for k, names in _ROWS.items() if name in names), None)
        if key and (value := _plain(cell)):
            found.setdefault(key, value)
    if smoking := found.pop("non_smoking", None):
        found["non_smoking"] = "禁煙" if smoking in ("不可", "Not allowed", "No") else smoking
    if policy := found.get("cancel_policy"):
        steps = re.findall(r"(\d+日前|前日|当日|予約時以降)(?:からのキャンセル)?\s*([\d.]+\s*[%％])", policy)
        found["cancel_policy"] = " / ".join(f"{when}: {fee}" for when, fee in steps) or policy
    return found


def _plain(markup: str) -> str:
    return " ".join(htmlmod.unescape(re.sub(r"<[^>]+>", " ", markup)).split())


def _parse_detail(page: str, url: str, *, locale: str = "tw") -> dict:
    """Parse an OMAKASE restaurant detail page from its schema.org JSON-LD."""
    slug = restaurant_id(url)
    ld = _extract_restaurant_ld(page)
    addr = ld.get("address") if isinstance(ld.get("address"), dict) else {}
    geo = ld.get("geo") if isinstance(ld.get("geo"), dict) else {}
    address = join_address(addr.get("addressRegion"), addr.get("addressLocality"), addr.get("streetAddress"))
    images = ld.get("image") or []
    if isinstance(images, str):
        images = [images]
    photo_urls = [u for u in images if isinstance(u, str) and u.startswith("https://")]
    courses = _parse_courses(ld)
    price_text = ld.get("priceRange") if isinstance(ld.get("priceRange"), str) else None
    budget_min, budget_max = _parse_price_range(price_text)
    canonical = booking_link(slug, locale) if slug else url
    return {
        **_parse_table(page),
        "provider": "omakase",
        "id": slug,
        "provider_id": f"omakase:{slug}" if slug else None,
        "name": ld.get("name") or slug,
        "url": canonical,
        "booking_url": canonical,
        "form_url": canonical,
        "description": ld.get("description"),
        "address": address or None,
        "postal_code": addr.get("postalCode"),
        "latitude": geo.get("latitude"),
        "longitude": geo.get("longitude"),
        "geo": {"lat": geo["latitude"], "lng": geo["longitude"]} if geo.get("latitude") and geo.get("longitude") else None,
        "telephone": ld.get("telephone"),
        "cuisine": ld.get("servesCuisine"),
        "genre": ld.get("servesCuisine"),
        "price_range": price_text,
        "budget_min": budget_min,
        "budget_max": budget_max,
        "courses": [{**c, "source_url": canonical} for c in courses],
        "menu_links": _menu_links(ld),
        "menu_status": "partial" if _menu_links(ld) else "unavailable",
        "menu_scope": "menu_link" if _menu_links(ld) else "courses_only",
        "photo_urls": photo_urls,
        "hero_photo_url": photo_urls[0] if photo_urls else None,
        "hero_photo_urls": photo_urls,
        "accepts_reservations": ld.get("acceptsReservations"),
    }


_BUTTONS = {"open": "このお店を予約する", "none": "ご予約可能な枠がありません", "waiting": "ご予約開始までお待ちください", "login": "ログインして空き枠を確認"}


def _public_seats(page: str) -> dict:
    """What the shop's Japanese page tells without a login. It names no free day, only a login shows those.

    `state`: open (some seat is on sale), none, waiting (sale not begun) or login (it does not say). `until` is the last
    day on sale, `next_sale` the Japan time at which more seats come."""
    text = _plain(page)
    until = re.search(r"現在の予約受付期間\D*(\d{4})年(\d{1,2})月(\d{1,2})日[^\d]{0,8}まで", text)
    more = re.search(r"次回枠の受付開始日時\s*(\d{4})年(\d{1,2})月(\d{1,2})日\D{0,6}(\d{1,2}:\d{2})", text)
    day = lambda found: "{:0>4}-{:0>2}-{:0>2}".format(*found.groups()[:3])
    state = next((name for name, words in _BUTTONS.items() if words in text), None)
    return {**({"state": state} if state else {}), **({"until": day(until)} if until else {}),
            **({"next_sale": f"{day(more)} {more[4]:0>5}"} if more else {})}


def _api_available_seats(slug: str, *, date: str | None = None, people: int | None = None) -> dict | None:
    """Query OMAKASE's Bearer-authenticated `/api/v1/restaurant/available_seats` when a token is configured."""
    token = (os.environ.get("OMAKASE_API_TOKEN") or "").strip()
    if not token:
        return None
    params = {"restaurant_slug": slug}
    if date:
        params["date"] = date
    if people:
        params["guests_count"] = people
    url = f"{API_BASE}/restaurant/available_seats?{urllib.parse.urlencode(params)}"
    raw = web.page(
        url,
        headers={
            "Accept": "application/json",
            "Authorization": f"Bearer {token}",
        },
        cache=False,
    )
    return json.loads(raw)


def _search_url(query: SearchQuery, *, page: int = 1) -> str:
    params: dict[str, str] = {}
    area = _area_param(query.area)
    if area:
        params["area"] = area
    cuisine = _cuisine_param(query.genre)
    if cuisine:
        params["cuisine"] = cuisine
    kw = (query.keyword or "").strip()
    if kw:
        params["search_keywords"] = kw
    if page > 1:
        params["page"] = str(int(page))
    qs = urllib.parse.urlencode(params)
    prefix = "/en" if str(query.locale).lower() == "en" else ""
    return f"{WEB_BASE}{prefix}/r" + (f"?{qs}" if qs else "")


class OmakaseCatalog(VenueCatalog):
    """Read-only OMAKASE catalog implementing Tabetai's VenueCatalog contract."""

    def restaurant_id(self, url: str) -> str | None:
        return restaurant_id(url)

    def booking_link(self, url: str, locale: str = "tw") -> str | None:
        return booking_link(url, locale)

    def search(self, query: SearchQuery) -> list[dict]:
        start_page = max(1, int(query.start_page or 1))
        pages = max(1, int(query.pages or 1))
        target = int(query.limit) if query.limit else None
        rows: list[dict] = []
        seen: set[str] = set()
        for page_num in range(start_page, start_page + pages):
            html_page = _fetch(_search_url(query, page=page_num), locale=query.locale)
            batch = _parse_listing(html_page, locale=query.locale)
            added = 0
            for row in batch:
                slug = row.get("id")
                if slug in seen:
                    continue
                seen.add(slug)
                rows.append(row)
                added += 1
                if target and len(rows) >= target:
                    return rows
            if added == 0:
                break
        return rows

    def listing(self, query: SearchQuery) -> list[dict]:
        """One request for a combined search, only when the wish fits.

        The list names the prefecture and nothing nearer. For a district its rows therefore stay without
        `area_genre`: they add booking pages to proven matches and are never offered by themselves."""
        if not suits(query):
            raise UnsupportedLookupError("OMAKASE only lists expensive set courses.", "no_cuisine")
        prefecture = _PREFECTURES.get(_prefecture(query.area))
        if not prefecture:
            raise UnsupportedLookupError(f"OMAKASE has no area for {query.area!r}.", "no_area")
        whole = "/" not in area_path(query.area)
        rows = self.search(replace(query, keyword=None, limit=50))
        return [{**row, "area_genre": f"{row['area']} / {row['genre']}" if whole and row["genre"] else None}
                for row in rows if row["area"] == prefecture][:query.limit]

    @property
    def lists_times(self) -> bool:
        """Its times need the user's own token. Without one, no answer must not read as full."""
        return bool((os.environ.get("OMAKASE_API_TOKEN") or "").strip())

    def identity(self, row: dict, locale: str = "tw") -> dict:
        """The list has no address. The restaurant's page does, which can prove a similar name."""
        return self.detail(row["url"], locale)

    def courses(self, venue: dict, locale: str = "tw") -> list[dict]:
        return self.detail(venue["url"], locale)["courses"]

    def menus(self, venue: dict, locale: str = "tw", info: dict | None = None) -> dict:
        detail = info if info is not None else self.detail(venue["url"], locale)
        return {"courses": detail.get("courses", []), "menu_links": detail.get("menu_links", []),
                "menu_status": detail.get("menu_status", "unavailable"),
                "menu_scope": detail.get("menu_scope", "courses_only")}

    def enrich_for_ranking(self, venue: dict, locale: str) -> dict:
        return self.detail(venue["url"], locale)

    def enrich_shortlist(self, venue: dict, locale: str, *, on_photos=None, detail: dict | None = None,
                         defer_courses: bool = False) -> dict:
        info = self.detail(venue["url"], locale) if detail is None else dict(detail)
        if on_photos:
            on_photos(info["hero_photo_urls"])
        return info

    def detail(self, url: str, locale: str = "tw") -> dict:
        slug = restaurant_id(url)
        if not slug:
            raise ValueError(f"Unsupported OMAKASE URL: {url}")
        target = booking_link(slug, locale)
        page = _fetch(target, locale=locale)
        return _parse_detail(page, target, locale=locale)

    def enrich(
        self,
        venue: dict,
        locale: str = "tw",
        *,
        include_gallery: bool = True,
        meal: str | None = None,
        menu_mode: str = "always",
    ) -> dict:
        info = self.detail(venue.get("url") or venue.get("booking_url") or "", locale)
        merged = {**venue, **{k: v for k, v in info.items() if v not in (None, [], "")}}
        if include_gallery and not merged.get("photo_urls") and info.get("photo_urls"):
            merged["photo_urls"] = info["photo_urls"]
        return merged

    def gallery(self, venue: dict, locale: str = "tw", *, categories=(1, 3, 4)) -> dict:
        info = self.detail(venue.get("url") or venue.get("booking_url") or "", locale)
        photos = info.get("photo_urls") or []
        return {"provider": "omakase", "url": info.get("url"), "photos": photos, "count": len(photos)}

    def seat_state(self, venue: dict, day: str, people, locale: str, time: str | None = None) -> str | None:
        """not_open_yet after the last day on sale, which the shop's page names. Its seats need a login."""
        told = _public_seats(_fetch(booking_link(venue.get("url"), "ja")))
        return "not_open_yet" if told.get("state") == "waiting" or day > told.get("until", day) else None

    def availability_slots(self, url: str, date: str, people: int = 2, locale: str = "tw") -> list[dict]:
        slug = restaurant_id(url)
        if not slug:
            return []
        data, _ = optional(lambda: _api_available_seats(slug, date=date, people=people), None)
        if not isinstance(data, dict):
            return []
        slots = data.get("available_seats") or data.get("slots") or []
        return [s for s in slots if isinstance(s, dict)]


def create_catalog() -> OmakaseCatalog:
    return OmakaseCatalog()


def booking_check(args) -> dict:
    """Pre-check an OMAKASE restaurant page and return courses, reservation URL, and auth status."""
    locale = getattr(args, "locale", "tw")
    slug = restaurant_id(getattr(args, "url", None))
    if not slug:
        raise ValueError("A valid OMAKASE restaurant URL or slug is required.")
    target = booking_link(slug, locale)
    detail = create_catalog().detail(target, locale)
    date = getattr(args, "date", None)
    people = getattr(args, "people", 2) or 2
    api_data, _ = optional(lambda: _api_available_seats(slug, date=date, people=people), None)
    result = {
        "provider": "omakase",
        "id": slug,
        "provider_id": f"omakase:{slug}",
        "name": detail.get("name"),
        "date": date,
        "time": getattr(args, "time", None),
        "people": people,
        "booking_url": target,
        "form_url": target,
        "courses": detail.get("courses") or [],
        "price_range": detail.get("price_range"),
        **({"form": {"cancel_policy": detail["cancel_policy"]}} if detail.get("cancel_policy") else {}),
        "checked_at": _utc_now_iso(),
    }
    if isinstance(api_data, dict):
        result["status"] = "ok"
        result["availability_status"] = "checked"
        result["slots"] = api_data.get("available_seats") or api_data.get("slots") or []
        return result
    told, _ = optional(lambda: _public_seats(_fetch(booking_link(slug, "ja"))), {})
    late = bool(date) and str(date) > told.get("until", str(date))
    return {
        **result,
        **({"public_seats": told} if told else {}),
        **({"open_until": told["until"]} if late else {}),
        "status": "unsupported",
        "availability_status": "auth_required",
        "reason": "bearer_token_missing",
        "note": (
            "OMAKASE's /api/v1/restaurant/available_seats requires `Authorization: Bearer <token>` "
            "(set OMAKASE_API_TOKEN to query live slots). The user can open booking_url to view seats and book."
        ),
    }

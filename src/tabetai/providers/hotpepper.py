"""Read-only Hot Pepper Gourmet provider (Recruit API + public web/CDP fallback)."""
from dataclasses import replace
from datetime import datetime, timezone
import html as htmlmod
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

from tabetai.ports.catalog import SearchQuery, VenueCatalog
from tabetai.domain.cuisines import cuisine_id, japanese_word
from tabetai.providers import browser_http
from tabetai.providers.cooldown import optional
from tabetai.providers.places import locate
from tabetai.providers.tabelog_areas import PREFECTURES, area_path

WEB_BASE = "https://www.hotpepper.jp"
DEFAULT_API_BASE = "https://webservice.recruit.co.jp/hotpepper/gourmet/v1/"
ALLOWED_WEB_HOSTS = {"www.hotpepper.jp", "hotpepper.jp"}
CREDIT_TEXT = "Powered by ホットペッパーグルメ Webサービス"
_ID_RE = re.compile(r"/str(J[0-9A-Za-z]{6,})(?:/|$)")
_RAW_ID_RE = re.compile(r"^J[0-9A-Za-z]{6,}$")

# Hot Pepper searches one prefecture at a time.
_PREFECTURE_SA = {
    "hokkaido": "SA41", "aomori": "SA51", "akita": "SA54", "yamagata": "SA55", "iwate": "SA52", "miyagi": "SA53",
    "fukushima": "SA56", "tokyo": "SA11", "kanagawa": "SA12", "saitama": "SA13", "chiba": "SA14", "tochigi": "SA16",
    "ibaraki": "SA15", "gunma": "SA17", "niigata": "SA61", "yamanashi": "SA65", "nagano": "SA66", "ishikawa": "SA63",
    "toyama": "SA62", "fukui": "SA64", "aichi": "SA33", "gifu": "SA31", "shizuoka": "SA32", "mie": "SA34",
    "osaka": "SA23", "hyogo": "SA24", "kyoto": "SA22", "shiga": "SA21", "nara": "SA25", "wakayama": "SA26",
    "okayama": "SA73", "hiroshima": "SA74", "tottori": "SA71", "shimane": "SA72", "yamaguchi": "SA75", "kagawa": "SA82",
    "tokushima": "SA81", "ehime": "SA83", "kochi": "SA84", "fukuoka": "SA91", "saga": "SA92", "nagasaki": "SA93",
    "kumamoto": "SA94", "oita": "SA95", "miyazaki": "SA96", "kagoshima": "SA97", "okinawa": "SA98",
}

# Districts, by the name on Hot Pepper's own link. A station name keeps 駅.
_DISTRICTS = {
    "浅草": "SA11/Y015/X051", "秋葉原": "SA11/Y020/X060", "錦糸町": "SA11/Y017/X193",
    "上野": "SA11/Y015/X045", "新宿": "SA11/Y055", "北千住": "SA11/Y016/X192", "池袋": "SA11/Y050",
    "蒲田": "SA11/Y026/X281", "築地": "SA11/Y005/X025", "五反田": "SA11/Y025/X086",
    "神楽坂": "SA11/Y006/X068", "人形町": "SA11/Y010/XA2S", "吉祥寺": "SA11/Y100/X200",
    "品川": "SA11/Y025/X075", "渋谷": "SA11/Y030", "中野": "SA11/Y060/X175",
    "大井町": "SA11/Y080/X216", "下北沢": "SA11/Y070/X171", "日本橋": "SA11/Y010/X035",
    "新橋": "SA11/Y005/X020", "水道橋": "SA11/Y006/X071", "恵比寿": "SA11/Y040/X115",
    "銀座": "SA11/Y005/X005", "立川": "SA11/Y110/X222", "神保町": "SA11/Y020/X070",
    "門前仲町": "SA11/Y018/X197", "浜松町": "SA11/Y025/X085", "三軒茶屋": "SA11/Y073/X137",
    "鎌倉": "SA12/Y853", "横浜": "SA12/Y135", "小田原": "SA12/Y854/X882", "箱根": "SA12/Y854/X880",
    "新横浜": "SA12/Y085/X271", "江ノ島": "SA12/Y853/XAKW", "横須賀": "SA12/Y855/X883",
    "川崎": "SA12/Y140/X280", "武蔵小杉": "SA12/Y084/X575", "木更津": "SA14/Y859",
    "館山": "SA14/Y121/X887", "銚子": "SA14/Y858/XBK4", "鴨川": "SA14/Y122/XBJG", "川越": "SA13/Y861",
    "秩父": "SA13/Y160/X890", "大宮": "SA13/Y130", "所沢": "SA13/Y845", "日光": "SA16/Y863/XCI1",
    "宇都宮": "SA16/Y580", "高崎": "SA17/Y966", "前橋": "SA17/Y929", "水戸": "SA15/Y924",
    "大洗": "SA15/Y927/XC04", "新大阪": "SA23/Y360/X424", "天王寺": "SA23/Y325",
    "大阪京橋": "SA23/Y310/X345", "梅田": "SA23/Y300", "難波": "SA23/Y315/X375", "天満": "SA23/Y310/XEIG",
    "江坂": "SA23/Y360/X422", "神戸": "SA24/Y370", "姫路": "SA24/Y850", "三宮": "SA24/Y370/X440",
    "明石": "SA24/Y371", "天橋立": "SA22/Y869/XE14", "舞鶴": "SA22/Y869/XE13",
    "彦根": "SA21/Y947/X796", "白浜": "SA26/Y400/X465", "名古屋": "SA33/Y200",
    "豊橋": "SA33/Y994/XHJC", "大須": "SA33/Y210/X472", "金山": "SA33/Y215/X480",
    "蒲郡": "SA33/Y875/XHJW", "沼津": "SA32/Y997/X922", "熱海": "SA32/Y876",
    "御殿場": "SA32/Y997/X920", "浜松": "SA32/Y800", "四日市": "SA34/Y971", "鳥羽": "SA34/Y991/X791",
    "高山": "SA31/Y879/X924", "函館": "SA41/Y883", "小樽": "SA41/Y884/X938", "札幌": "SA41/Y505",
    "富良野": "SA41/Y502/X942", "帯広": "SA41/Y885/X941", "仙台": "SA53/Y550",
    "松島": "SA53/Y554/X944", "盛岡": "SA52/Y915", "会津若松": "SA56/Y890", "弘前": "SA51/Y911",
    "鶴岡": "SA55/Y922/XL03", "軽井沢": "SA66/Y941", "松本": "SA66/Y940", "金沢": "SA63/Y840",
    "山中湖": "SA65/Y936/XO01", "甲府": "SA65/Y973", "越後湯沢": "SA61/Y828/XM0F", "敦賀": "SA64/Y935",
    "尾道": "SA74/Y894", "呉": "SA74/Y986", "下関": "SA75/Y957", "倉敷": "SA73/Y611",
    "松江": "SA72/Y955", "米子": "SA71/Y954/X469", "今治": "SA83/Y898", "博多": "SA91/Y700",
    "小倉": "SA91/Y730/X730", "久留米": "SA91/Y900", "石垣島": "SA98/Y963/X117", "阿蘇": "SA94/Y905",
    "佐世保": "SA93/Y741/X968", "鳥栖": "SA92/Y960/XU00", "天文館": "SA97/Y780/X780",
    "湯布院": "SA95/Y751/X970", "延岡": "SA96/Y907/XW04", "銀座駅": "SA11/Y005/X005",
    "池袋駅": "SA11/Y050/XA9B", "新宿駅": "SA11/Y055/XA06", "浅草駅": "SA11/Y015/X051",
    "吉祥寺駅": "SA11/Y100/X200", "渋谷駅": "SA11/Y030/XA0S", "秋葉原駅": "SA11/Y020/X060",
    "上野駅": "SA11/Y015/X045", "恵比寿駅": "SA11/Y040/X115", "表参道駅": "SA11/Y035/X110",
    "神楽坂駅": "SA11/Y006/X068", "新橋駅": "SA11/Y005/X020", "東京駅": "SA11/Y010/X030",
    "自由が丘駅": "SA11/Y046/X136", "亀戸駅": "SA11/Y017/X198", "人形町駅": "SA11/Y010/XA2S",
    "下北沢駅": "SA11/Y070/X171", "六本木駅": "SA11/Y045/X130", "品川駅": "SA11/Y025/X075",
    "八王子駅": "SA11/Y110/X220", "鎌倉駅": "SA12/Y853/X876", "小田原駅": "SA12/Y854/X882",
    "横浜駅": "SA12/Y135/X270", "千葉駅": "SA14/Y115/X230", "宇都宮駅": "SA16/Y580/XCIK",
    "京都駅": "SA22/Y435/X434", "大阪駅": "SA23/Y300/X300", "梅田駅": "SA23/Y300/XEI0",
    "神戸駅": "SA24/Y370/X441", "浜松駅": "SA32/Y800/X800", "名古屋駅": "SA33/Y200/X450",
    "札幌駅": "SA41/Y505/X501", "函館駅": "SA41/Y883/X935", "旭川駅": "SA41/Y530/X530",
    "仙台駅": "SA53/Y550/X551", "新潟駅": "SA61/Y820/X820", "甲府駅": "SA65/Y973/X694",
    "岡山駅": "SA73/Y610/X609", "尾道駅": "SA74/Y894/X955", "広島駅": "SA74/Y605/X604",
    "徳島駅": "SA81/Y660/X660", "博多駅": "SA91/Y700/X701", "上野広小路": "SA11/Y015/XA1S",
    "御徒町": "SA11/Y015/XA1T", "湯島": "SA11/Y015/XA1U", "末広町": "SA11/Y015/XA1V",
    "蔵前": "SA11/Y015/XA1W", "田原町": "SA11/Y015/XA1X", "鶯谷": "SA11/Y015/X050",
    "入谷": "SA11/Y015/XA1Y", "三ノ輪": "SA11/Y015/XA1Z", "本所吾妻橋": "SA11/Y015/XA20",
}


class UnsupportedLookupError(ValueError):
    """Raised when direct Hot Pepper API lookup is requested without credentials."""

    def __init__(self, message: str, *, booking_url: str | None = None, shop_id: str | None = None,
                 reason: str = "credentials_missing"):
        super().__init__(message)
        self.payload = {
            "provider": "hotpepper",
            "status": "unsupported",
            "availability_status": "unsupported",
            "reason": reason,
            "id": shop_id,
            "provider_id": f"hotpepper:{shop_id}" if shop_id else None,
            "booking_url": booking_url,
            "error": message,
        }


class HotPepperAPIError(OSError):
    """Structured error for Hot Pepper Gourmet API failures or rate limits."""

    def __init__(self, message: str, *, status: int | None = None, retry_after: str | None = None):
        super().__init__(message)
        self.code = status
        self.payload = {
            "provider": "hotpepper",
            "status": status,
            "error": message,
        }
        if status == 429:
            self.payload["reason"] = "rate_limited"
            if retry_after is not None:
                try:
                    self.payload["retry_after_s"] = int(retry_after)
                except ValueError:
                    pass
        elif status in (401, 403):
            self.payload["reason"] = "unauthorized"


_CALENDAR_MARKS = {
    "◎": ("instant_plenty", "有空位（餘位充足，可即時預約）"),
    "○": ("instant_available", "有空位（可即時預約）"),
    "△": ("limited_seats", "剩少量空位（部分方案或時段需確認）"),
    "×": ("full", "已滿席"),
    "TEL": ("phone_only", "僅限電話預約"),
}


def describe_calendar_mark(mark: str | None) -> tuple[str, str]:
    """Return (code, human_meaning) for a Hot Pepper calendar mark."""
    key = (mark or "").strip()
    if key in _CALENDAR_MARKS:
        return _CALENDAR_MARKS[key]
    return ("unknown", "日曆沒有這天的資料，是否有位未確認")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _clean(s: str | None) -> str:
    return re.sub(r"\s+", " ", htmlmod.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def fetch_web(url: str, locale: str = "tw") -> str:
    """Read a public www.hotpepper.jp page."""
    return browser_http.fetch_plain(url)


def fetch_web_xhr(origin_url: str, target_url: str) -> str:
    """Read a page fragment, such as the seat calendar. It answers 400 without the page it belongs to."""
    return browser_http.fetch_plain(target_url, cache=False, headers={
        "Referer": origin_url, "X-Requested-With": "XMLHttpRequest"})


def is_hotpepper_url(url: str | None) -> bool:
    """Return True if the URL points to an official Hot Pepper Gourmet web host."""
    if not url:
        return False
    parts = urllib.parse.urlsplit(url.strip())
    return (
        parts.scheme == "https"
        and (parts.hostname or "").lower() in ALLOWED_WEB_HOSTS
        and parts.port in (None, 443)
        and parts.username is None
        and parts.password is None
    )


def hotpepper_id(url: str | None) -> str | None:
    """Extract the shop ID (e.g. J000000000) from an official Hot Pepper URL."""
    if not is_hotpepper_url(url):
        return None
    parts = urllib.parse.urlsplit(url.strip())
    m = _ID_RE.search(parts.path)
    return m.group(1) if m else None


def canonical_url(url_or_id: str | None) -> str | None:
    """Return the canonical official Hot Pepper Gourmet restaurant URL."""
    if not url_or_id:
        return None
    raw = url_or_id.strip()
    sid = hotpepper_id(raw) if "://" in raw else (raw if _RAW_ID_RE.fullmatch(raw) else None)
    if not sid:
        return None
    return f"{WEB_BASE}/str{sid}/"


def booking_url(url_or_id: str | None, locale: str = "tw") -> str | None:
    """Return the official Hot Pepper Gourmet page URL for reservation/coupons."""
    return canonical_url(url_or_id)


def _validate_api_base(base_url: str) -> str:
    parts = urllib.parse.urlsplit(base_url.strip())
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
    ):
        raise ValueError("Hot Pepper API base URL must be an HTTPS URL without embedded credentials.")
    return base_url.rstrip("/") + "/"


def _env_api_key() -> str | None:
    for key in ("TABETAI_HOTPEPPER_API_KEY", "RECRUIT_API_KEY"):
        value = (os.environ.get(key) or "").strip()
        if value:
            return value
    return None


def _env_api_base() -> str:
    return (os.environ.get("TABETAI_HOTPEPPER_BASE_URL") or DEFAULT_API_BASE).strip()


def _default_request(url: str, headers: dict[str, str], timeout: float) -> dict:
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(4 * 1024 * 1024).decode("utf-8")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as err:
        retry_after = err.headers.get("Retry-After") if err.headers else None
        status = err.code
        if status == 429:
            raise HotPepperAPIError(
                "Hot Pepper API rate limit reached; retry after cooldown.",
                status=429,
                retry_after=retry_after,
            ) from err
        if status in (401, 403):
            raise HotPepperAPIError("Hot Pepper API refused credentials or access.", status=status) from err
        raise HotPepperAPIError(f"Hot Pepper API HTTP {status}", status=status) from err
    except (urllib.error.URLError, TimeoutError, ValueError) as err:
        raise HotPepperAPIError(f"Hot Pepper API request failed: {err}") from err


def _extract_photos(shop: dict) -> list[str]:
    photos: list[str] = []
    photo = shop.get("photo") or {}
    for device in ("pc", "mobile"):
        block = photo.get(device) or {}
        for size in ("l", "m", "s"):
            u = block.get(size)
            if isinstance(u, str) and u.startswith("https://") and u not in photos:
                photos.append(u)
    return photos[:8]


def _format_area_genre(shop: dict) -> str:
    parts = []
    for key in ("middle_area", "small_area", "large_area"):
        area = shop.get(key)
        if isinstance(area, dict) and area.get("name"):
            parts.append(str(area["name"]).strip())
            break
    genre = shop.get("genre")
    if isinstance(genre, dict) and genre.get("name"):
        parts.append(str(genre["name"]).strip())
    return " / ".join(parts)


def _normalize_shop(shop: dict, *, checked_at: str) -> dict:
    sid = str(shop.get("id") or "").strip()
    urls = shop.get("urls") or {}
    pc_url = urls.get("pc") if is_hotpepper_url(urls.get("pc")) else canonical_url(sid)
    handoff = pc_url or canonical_url(sid)
    budget = shop.get("budget") or {}
    budget_name = budget.get("average") or budget.get("name")
    photos = _extract_photos(shop)
    return {
        "provider": "hotpepper",
        "id": sid,
        "provider_id": f"hotpepper:{sid}" if sid else None,
        "name": shop.get("name"),
        "url": pc_url,
        "booking_url": handoff,
        "area_genre": _format_area_genre(shop),
        "rating": None,
        "reviews": None,
        "budget_lunch": None,
        "budget_dinner": budget_name,
        "budget_lunch_low": None,
        "available_times": [],
        "online_booking": True if handoff else None,
        "credit": CREDIT_TEXT,
        "checked_at": checked_at,
        "hero_photo_url": photos[0] if photos else None,
        "hero_photo_urls": photos,
    }


def _normalize_detail(shop: dict, *, checked_at: str) -> dict:
    base = _normalize_shop(shop, checked_at=checked_at)
    genre = shop.get("genre") or {}
    sub_genre = shop.get("sub_genre") or {}
    cuisines = [g.get("name") for g in (genre, sub_genre) if isinstance(g, dict) and g.get("name")]
    lat = shop.get("lat")
    lng = shop.get("lng")
    geo = {"lat": lat, "lng": lng} if lat is not None and lng is not None else None
    return {
        **base,
        "cuisine": " / ".join(cuisines) if cuisines else None,
        "address": shop.get("address"),
        "access": shop.get("access"),
        "hours": shop.get("open"),
        "closed": shop.get("close"),
        "budget": base["budget_dinner"],
        "seats": str(shop["capacity"]) if shop.get("capacity") is not None else None,
        "geo": geo,
        "course_available": shop.get("course"),
        "free_drink": shop.get("free_drink"),
        "free_food": shop.get("free_food"),
        "private_room": shop.get("private_room"),
        "non_smoking": shop.get("non_smoking"),
        "payment_methods": shop.get("card"),
        "coupon_urls": shop.get("coupon_urls"),
        "reviews_recent": [],
        "_directory_only": True,
    }


def parse_courses(page: str, shop_id: str | None = None) -> list[dict]:
    """Parse course blocks from https://www.hotpepper.jp/strJ.../course/ HTML."""
    courses: list[dict] = []
    parts = re.split(r'<div[^>]+class=["\'][^"\']*courseCassetteContent[^"\']*["\']', page)
    for idx, block in enumerate(parts[1:], start=1):
        prev = parts[idx - 1][-600:]
        title_p = re.search(r'<p[^>]+class=["\'][^"\']*courseCassetteTitle[^"\']*["\'][^>]*>(.*?)</p>', prev, re.S)
        href_m = re.search(r'href=["\'](/strJ[0-9A-Za-z]{6,}/course_[^"\']+)["\']', prev + block)
        title = _clean(title_p.group(1)) if title_p else None
        if not title:
            for tm in re.finditer(r"<li[^>]*>(.*?)</li>", block, re.S):
                cand = _clean(tm.group(1))
                if cand and not cand.startswith("コース品数") and not cand.startswith("利用人数") and not cand.startswith("予約締切") and "円" not in cand[:20]:
                    title = cand
                    break
        price_num_m = re.search(r'class=["\']priceNumber["\'][^>]*>(.*?)</span>', block, re.S)
        price_str = None
        price_num = None
        if price_num_m:
            raw_num = _clean(price_num_m.group(1))
            price_str = f"{raw_num}円"
            try:
                price_num = int(raw_num.replace(",", ""))
            except ValueError:
                pass
        items_m = re.search(r"(コース品数：[^<]+)", block)
        limit_m = re.search(r"予約締切：([^<\n]+)", block)
        photo_m = re.search(r'src=["\'](https://imgfp\.hotp\.jp/IMGH/[^"\']+)["\']', block)
        if title or href_m:
            courses.append({
                "name": title or "Course",
                "price": price_str,
                "price_num": price_num,
                "description": _clean(items_m.group(1)) if items_m else None,
                "reserve_limit": _clean(limit_m.group(1)) if limit_m else None,
                "url": f"{WEB_BASE}{href_m.group(1)}" if href_m else canonical_url(shop_id),
                "photo": photo_m.group(1) if photo_m else None,
            })
    return courses


def parse_menus(page: str) -> list[dict]:
    """Parse food/drink menu items from https://www.hotpepper.jp/strJ.../food/ HTML."""
    items: list[dict] = []
    for li_m in re.finditer(r"<li[^>]*>(.*?)</li>", page, re.S):
        block = li_m.group(1)
        title_m = re.search(r'<h4[^>]+class=["\']title["\'][^>]*>(.*?)</h4>', block, re.S)
        if not title_m:
            continue
        price_m = re.search(r'<p[^>]+class=["\']price["\'][^>]*>(.*?)</p>', block, re.S)
        desc_m = re.search(r'<p[^>]+class=["\']text["\'][^>]*>(.*?)</p>', block, re.S)
        items.append({
            "name": _clean(title_m.group(1)),
            "price": _clean(price_m.group(1)) if price_m else None,
            "description": _clean(desc_m.group(1)) if desc_m else None,
        })
    return items


def parse_calendar(page: str) -> dict[str, str]:
    """Parse /CSP/psi060/ajaxCalendar HTML into {YYYYMMDD: mark}."""
    marks: dict[str, str] = {}
    for m in re.finditer(
        r'RDT=(\d{8})["\'][^>]*>.*?<p class=["\']cellMark["\']>(.*?)</p>',
        page,
        re.S | re.I,
    ):
        marks[m.group(1)] = _clean(m.group(2))
    return marks


def parse_web_search(page: str, *, limit: int = 10) -> list[dict]:
    """Parse shop cards from www.hotpepper.jp search / area listing HTML."""
    checked_at = _utc_now_iso()
    rows: list[dict] = []
    seen: set[str] = set()
    # Each card starts with its cuisine and district, such as 焼肉・ホルモン｜上野.
    labels = [(m.start(), _clean(m.group(1))) for m in re.finditer(r'class="parentGenreName">([^<]*)<', page)]
    for m in re.finditer(
        r'<a[^>]+href=["\'](/str(J[0-9A-Za-z]{6,})/)["\'][^>]*>(.*?)</a>',
        page,
        re.S | re.I,
    ):
        sid = m.group(2)
        name = _clean(m.group(3))
        if not name or sid in seen or len(name) < 2:
            continue
        if "マップ" in name or "地図" in name or "クーポン" in name:
            continue
        seen.add(sid)
        ctx = page[max(0, m.start() - 600):min(len(page), m.end() + 800)]
        photo_m = re.search(r'src=["\'](https://imgfp\.hotp\.jp/IMGH/[^"\']+)["\']', ctx)
        canon = canonical_url(sid)
        label = next((text for at, text in reversed(labels) if at < m.start()), "") or ""
        between = page[max((at for at, _ in labels if at < m.start()), default=m.start()):m.start()]
        cuisine, _, district = label.partition("｜")
        # A label belongs to one shop only: another shop's link in between ends it.
        own = district and not (set(re.findall(r'/str(J[0-9A-Za-z]{6,})/', between)) - {sid})
        rows.append({
            "provider": "hotpepper",
            "id": sid,
            "provider_id": f"hotpepper:{sid}",
            "name": name,
            "url": canon,
            "booking_url": canon,
            "area_genre": f"{district} / {cuisine}" if own else None,
            "rating": None,
            "reviews": None,
            "budget_lunch": None,
            "budget_dinner": None,
            "budget_lunch_low": None,
            "available_times": [],
            "online_booking": True,
            "checked_at": checked_at,
            "hero_photo_url": photo_m.group(1) if photo_m else None,
            "hero_photo_urls": [photo_m.group(1)] if photo_m else [],
        })
        if len(rows) >= limit:
            break
    return rows


def parse_web_detail(page: str, url: str) -> dict:
    """Parse restaurant detail from www.hotpepper.jp/strJ.../ HTML."""
    sid = hotpepper_id(url)
    canon = canonical_url(sid or url) or url
    checked_at = _utc_now_iso()
    info: dict = {
        "provider": "hotpepper",
        "id": sid,
        "provider_id": f"hotpepper:{sid}" if sid else None,
        "name": None,
        "url": canon,
        "booking_url": canon,
        "cuisine": None,
        "address": None,
        "telephone": None,
        "budget": None,
        "budget_dinner": None,
        "geo": None,
        "rating": None,
        "reviews": None,
        "hero_photo_url": None,
        "hero_photo_urls": [],
        "courses": [],
        "menus": [],
        "online_booking": True,
        "checked_at": checked_at,
        "_directory_only": True,
    }
    for m in re.finditer(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', page, re.S | re.I):
        try:
            data = json.loads(m.group(1))
        except Exception:
            continue
        if isinstance(data, list):
            data = next((d for d in data if isinstance(d, dict) and d.get("@type") in ("Restaurant", "LocalBusiness")), None)
        if not isinstance(data, dict) or data.get("@type") not in ("Restaurant", "LocalBusiness"):
            continue
        info["name"] = _clean(data.get("name")) or None
        cuisine = data.get("servesCuisine")
        if isinstance(cuisine, list):
            cuisine = " / ".join(str(c).strip() for c in cuisine if c)
        info["cuisine"] = _clean(cuisine) if isinstance(cuisine, str) else None
        info["telephone"] = _clean(data.get("telephone")) or None
        info["budget"] = _clean(data.get("priceRange")) or None
        info["budget_dinner"] = info["budget"]
        addr = data.get("address")
        if isinstance(addr, dict):
            info["address"] = "".join(str(addr.get(k) or "").strip() for k in ("addressRegion", "addressLocality", "streetAddress")) or None
        elif isinstance(addr, str):
            info["address"] = _clean(addr) or None
        geo = data.get("geo") or {}
        if isinstance(geo, dict) and geo.get("latitude") is not None and geo.get("longitude") is not None:
            info["geo"] = {"lat": geo["latitude"], "lng": geo["longitude"]}
        break

    if not info["name"]:
        tm = re.search(r"<title>(.*?)</title>", page, re.S | re.I)
        if tm:
            t = re.sub(r"\s*[|｜]\s*ホットペッパーグルメ.*$", "", _clean(tm.group(1))).strip()
            info["name"] = t or None

    photos: list[str] = []
    for pm in re.findall(r'property=["\']og:image["\'][^>]+content=["\'](https://[^"\']+)["\']', page, re.I):
        if pm not in photos:
            photos.append(pm)
    for pm in re.findall(r'src=["\'](https://imgfp\.hotp\.jp/IMGH/[^"\']+\.jpg)["\']', page, re.I):
        if pm not in photos:
            photos.append(pm)
    info["hero_photo_urls"] = photos[:8]
    info["hero_photo_url"] = photos[0] if photos else None
    return info


def _resolve_area(area: str | None) -> tuple[str, str | None, dict]:
    """(area code path, place name to add to the text, what that covers)."""
    path = area_path(area)
    prefecture = (path or "").split("/")[0]
    if prefecture not in _PREFECTURE_SA:
        raise UnsupportedLookupError(
            f"Hot Pepper has no area for {area!r}; ask for a city, station or prefecture." if area
            else "Hot Pepper search needs an area.", reason="no_area")
    code, place = _PREFECTURE_SA[prefecture], locate(area)
    if place:
        names = [place.name] + ([place.name + "駅"] if path.count("/") == 2 else [])
        district = next((_DISTRICTS[n] for n in names if _DISTRICTS.get(n, "").startswith(code + "/")), None)
        if district:
            return district, None, {"name": place.name, "wider_than_asked": False}
        if place.name != PREFECTURES[prefecture][0]:  # 福岡 as text would match the whole prefecture
            return code, place.name, {"name": place.name, "wider_than_asked": False}
    return code, None, {"name": PREFECTURES[prefecture][0], "wider_than_asked": path != prefecture}


# Hot Pepper's own cuisine pages. A cuisine that only has a broader page is left out:
# 和食 for sushi would mostly list other food.
_GENRE_PAGES = {
    "izakaya": "G001", "washoku": "G004", "italian": "G006", "chinese": "G007", "yakiniku": "G008",
    "bar": "G012", "ramen": "G013", "cafe": "G014", "dessert": "G014", "okonomiyaki": "G016",
    "monjayaki": "G016", "korean": "G017",
}


class HotPepperCatalog:
    """Read-only Hot Pepper Gourmet adapter implementing VenueCatalog."""

    lists_times = False  # the calendar marks days only

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float = 25.0,
        request_fn=None,
        web_fetch_fn=None,
        web_xhr_fn=None,
        use_web: bool = True,
    ):
        self._api_key = (api_key if api_key is not None else _env_api_key()) or None
        self._base_url = _validate_api_base(base_url if base_url is not None else _env_api_base())
        self._timeout = timeout
        self._request = request_fn or _default_request
        self._web_fetch = web_fetch_fn or fetch_web
        self._web_xhr = web_xhr_fn or fetch_web_xhr
        self._use_web = use_web
        self.area_searched = None  # set by a web search

    @property
    def supports_direct_lookup(self) -> bool:
        return bool(self._api_key) or self._use_web

    @staticmethod
    def restaurant_id(url: str) -> str | None:
        return hotpepper_id(url)

    @staticmethod
    def booking_link(url: str, locale: str = "tw") -> str | None:
        return booking_url(url, locale)

    def _get(self, params: dict) -> dict:
        if not self._api_key:
            raise UnsupportedLookupError(
                "Hot Pepper Gourmet direct lookup requires an API key (TABETAI_HOTPEPPER_API_KEY)."
            )
        clean_params = {
            "key": self._api_key,
            "format": "json",
            **{k: v for k, v in params.items() if v is not None and v != ""},
        }
        url = f"{self._base_url}?{urllib.parse.urlencode(clean_params)}"
        payload = self._request(url, {"Accept": "application/json"}, self._timeout)
        results = payload.get("results") if isinstance(payload, dict) else None
        if isinstance(results, dict) and results.get("error"):
            err = results["error"][0] if isinstance(results["error"], list) else results["error"]
            msg = err.get("message") if isinstance(err, dict) else str(err)
            code = err.get("code") if isinstance(err, dict) else None
            raise HotPepperAPIError(f"Hot Pepper API error: {msg}", status=400 if code else None)
        return results if isinstance(results, dict) else {}

    def _list(self, code: str, words: list[str], locale: str, count: int) -> list[dict]:
        url = f"{WEB_BASE}/{code}/"
        if words:
            fields = dict(zip(("SA", "MA", "SMA"), code.split("/")))
            url = f"{WEB_BASE}/CSP/psh010/doBasic?" + urllib.parse.urlencode({"FWT": " ".join(words), **fields})
        return parse_web_search(self._web_fetch(url, locale), limit=count)

    def search(self, query: SearchQuery) -> list[dict]:
        count = max(1, min(int(query.limit or 10), 100))
        if self._api_key:
            checked_at = _utc_now_iso()
            terms = [t for t in (query.area, query.keyword, japanese_word(query.genre)) if t]
            start = 1 + max(0, int(query.start_page or 1) - 1) * count
            params = {"keyword": " ".join(terms) if terms else None, "count": count, "start": start, "order": 4}
            results = self._get(params)
            shops = results.get("shop") or []
            rows = [_normalize_shop(shop, checked_at=checked_at) for shop in shops if isinstance(shop, dict)][:count]
        elif self._use_web:
            code, place, self.area_searched = _resolve_area(query.area)
            words = [t for t in (japanese_word(query.keyword), japanese_word(query.genre)) if t]
            rows = self._list(code, [place, *words] if place else words, query.locale, count)
            if place and not rows:  # no shop mentions the place: look across the prefecture, and say so
                self.area_searched = {"name": PREFECTURES[area_path(query.area).split("/")[0]][0],
                                      "wider_than_asked": True}
                rows = self._list(code, words, query.locale, count)
        else:
            raise UnsupportedLookupError(
                "Hot Pepper Gourmet direct lookup requires an API key (TABETAI_HOTPEPPER_API_KEY)."
            )

        if query.vacancy_date and self._use_web:
            people = int(query.people or 2)
            for row in rows[:5]:
                row["available_times"], _ = optional(lambda: self.availability_slots(
                    row, query.vacancy_date, people, query.locale, target_time=query.vacancy_time), [])
        return rows

    def listing(self, query: SearchQuery) -> list[dict]:
        """One request for a combined search, never through /CSP/, which robots.txt disallows."""
        if self._api_key:
            return self.search(replace(query, vacancy_date=None))
        code, place, _ = _resolve_area(query.area)
        genre = _GENRE_PAGES.get(cuisine_id(query.genre))
        if place or "/" not in code:
            raise UnsupportedLookupError(f"Hot Pepper has no district page for {query.area!r}.", reason="no_area")
        if not genre or query.keyword:
            raise UnsupportedLookupError(f"Hot Pepper has no page for {query.genre!r}.", reason="no_cuisine")
        return self._list(f"{code}/{genre}", [], query.locale, query.limit)

    def identity(self, row: dict, locale: str = "tw") -> dict:
        """Phone and position from the shop page alone, to prove a match."""
        page = parse_web_detail(self._web_fetch(canonical_url(row["url"]), locale), row["url"])
        return {"telephone": page.get("telephone"), "geo": page.get("geo")}

    def detail(self, url: str, locale: str = "tw") -> dict:
        sid = hotpepper_id(url)
        if not sid:
            raise ValueError("detail needs an official Hot Pepper Gourmet restaurant URL")
        if self._api_key:
            checked_at = _utc_now_iso()
            results = self._get({"id": sid})
            shops = results.get("shop") or []
            if not shops or not isinstance(shops[0], dict):
                raise ValueError("Hot Pepper Gourmet restaurant details were not found")
            info = _normalize_detail(shops[0], checked_at=checked_at)
        elif self._use_web:
            canon = canonical_url(sid)
            page = self._web_fetch(canon, locale)
            info = parse_web_detail(page, canon)
        else:
            raise UnsupportedLookupError(
                "Hot Pepper Gourmet direct lookup requires an API key (TABETAI_HOTPEPPER_API_KEY).",
                booking_url=booking_url(sid, locale),
                shop_id=sid,
            )

        if self._use_web:
            venue = {"id": sid, "url": info["url"]}
            info["courses"], courses_read = optional(lambda: self.courses(venue, locale), [])
            info["menus"], menus_read = optional(lambda: self.menus(venue, locale, info)["menus"], [])
            failed = [part for part, read in (("courses", courses_read), ("menus", menus_read)) if not read]
            if failed:
                info["read_failed"] = failed
            info["course_count"] = len(info["courses"])
        return info

    def courses(self, venue: dict, locale: str = "tw") -> list[dict]:
        sid = venue.get("id") or hotpepper_id(venue.get("url"))
        if not sid or not self._use_web:
            return []
        html = self._web_fetch(f"{WEB_BASE}/str{sid}/course/", locale)
        return parse_courses(html, sid)

    def menus(self, venue: dict, locale: str = "tw", info: dict | None = None) -> dict:
        sid = venue.get("id") or hotpepper_id(venue.get("url"))
        if not sid or not self._use_web:
            return {"menus": []}
        html = self._web_fetch(f"{WEB_BASE}/str{sid}/food/", locale)
        return {"menus": parse_menus(html)}

    def calendar_mark(self, venue: dict, day: str, people=2) -> str | None:
        """Fetch date-level availability mark (◎/○/△/×/TEL) from ajaxCalendar."""
        sid = venue.get("id") or hotpepper_id(venue.get("url"))
        if not sid or not self._use_web:
            return None
        cdt = day.replace("-", "")[:6]
        rdt = day.replace("-", "")[:8]
        params = urllib.parse.urlencode({"CDT": cdt, "RPN": str(int(people or 2)), "RTM": "", "SP": sid})
        cal_url = f"{WEB_BASE}/CSP/psi060/ajaxCalendar?{params}"
        html = self._web_xhr(f"{WEB_BASE}/str{sid}/yoyaku/", cal_url)
        return parse_calendar(html).get(rdt)

    def availability_slots(
        self,
        venue: dict,
        day: str,
        people,
        locale: str = "tw",
        *,
        target_time: str | None = None,
    ) -> list[str]:
        """Hot Pepper ajaxCalendar only reports date-level marks, never per-hour slots."""
        self.calendar_mark(venue, day, people)
        return []

    def enrich(
        self,
        venue: dict,
        locale: str,
        *,
        include_gallery: bool = True,
        meal: str | None = None,
        menu_mode: str = "always",
    ) -> dict:
        info = self.detail(venue["url"], locale)
        if not include_gallery:
            info["hero_photo_urls"] = info.get("hero_photo_urls", [])[:1]
        return info

    @staticmethod
    def discovery_filters(query: SearchQuery) -> dict:
        return {"area": query.area, "keyword": query.keyword, "genre": query.genre}

    @staticmethod
    def http_stats() -> dict:
        return {}

    def enrich_for_ranking(self, venue: dict, locale: str) -> dict:
        return self.detail(venue["url"], locale)

    def enrich_shortlist(
        self,
        venue: dict,
        locale: str,
        *,
        on_photos=None,
        detail: dict | None = None,
        defer_courses: bool = False,
    ) -> dict:
        info = self.detail(venue["url"], locale) if detail is None else dict(detail)
        if on_photos:
            on_photos(info.get("hero_photo_urls") or [])
        return info

    def gallery(self, venue: dict, locale: str, *, categories=(1, 3, 4)) -> dict:
        info = self.detail(venue["url"], locale)
        return {"url": info["url"], "photos": info.get("hero_photo_urls") or []}


def create_catalog(**kwargs) -> VenueCatalog:
    return HotPepperCatalog(**kwargs)


def search(args, *, catalog: HotPepperCatalog | None = None) -> dict:
    """CLI-compatible search entrypoint using Recruit API or live Hot Pepper web."""
    cat = catalog or HotPepperCatalog()
    query = SearchQuery(
        area=getattr(args, "area", None),
        keyword=getattr(args, "keyword", None),
        genre=getattr(args, "genre", None),
        vacancy_date=getattr(args, "vacancy_date", None),
        vacancy_time=getattr(args, "vacancy_time", None),
        people=getattr(args, "people", None),
        pages=getattr(args, "pages", 1),
        limit=getattr(args, "limit", 10),
        locale=getattr(args, "locale", "tw"),
        min_rating=getattr(args, "min_rating", None),
        max_lunch_budget=getattr(args, "max_lunch_budget", None),
    )
    if not cat.supports_direct_lookup:
        return {
            "provider": "hotpepper",
            "status": "unsupported",
            "availability_status": "unsupported",
            "reason": "credentials_missing",
            "results": [],
            "note": "Hot Pepper Gourmet direct lookup requires an API key (TABETAI_HOTPEPPER_API_KEY).",
        }
    try:
        rows = cat.search(query)
    except UnsupportedLookupError as error:
        if error.payload["reason"] != "no_area":
            raise
        return {**error.payload, "results": [], "note": str(error)}
    return {
        **({"area_searched": cat.area_searched} if cat.area_searched else {}),
        "provider": "hotpepper",
        "status": "ok",
        "availability_status": "available" if query.vacancy_date else "not_checked",
        "credit": CREDIT_TEXT if cat._api_key else None,
        "kept": len(rows),
        "results": rows,
    }


def detail(args, *, catalog: HotPepperCatalog | None = None) -> dict:
    """CLI-compatible detail entrypoint returning restaurant metadata, courses, and menus."""
    cat = catalog or HotPepperCatalog()
    url = getattr(args, "url", None)
    locale = getattr(args, "locale", "tw")
    sid = hotpepper_id(url)
    if not sid:
        raise ValueError("detail needs an official Hot Pepper Gourmet restaurant URL")
    if not cat.supports_direct_lookup:
        return {
            "provider": "hotpepper",
            "status": "unsupported",
            "availability_status": "unsupported",
            "reason": "credentials_missing",
            "id": sid,
            "provider_id": f"hotpepper:{sid}",
            "url": canonical_url(sid),
            "booking_url": booking_url(sid, locale),
            "name": None,
            "rating": None,
            "reviews": None,
            "online_booking": True,
            "note": "Direct Hot Pepper Gourmet lookup is unsupported without an API key; "
                    "use booking_url for the official restaurant page.",
        }
    return cat.detail(url, locale)


def booking_check(args, *, catalog: HotPepperCatalog | None = None) -> dict:
    """Pre-check Hot Pepper date-level calendar availability and course deadlines (never submits)."""
    cat = catalog or HotPepperCatalog()
    url = getattr(args, "url", None)
    sid = getattr(args, "id", None) or hotpepper_id(url)
    if not sid:
        raise ValueError("booking-check needs --url or --id for Hot Pepper")
    locale = getattr(args, "locale", "tw")
    people = getattr(args, "people", 2) or 2
    wanted = getattr(args, "time", None)
    rdt = args.date.replace("-", "")[:8]
    mark = cat.calendar_mark({"id": sid}, args.date, people)
    mark_code, mark_meaning = describe_calendar_mark(mark)
    date_available = None if mark_code == "unknown" else mark in ("◎", "○", "△")
    course_list, courses_read = optional(lambda: cat.courses({"id": sid}, locale), [])
    form_url = f"{WEB_BASE}/str{sid}/yoyaku/?RDT={rdt}&RPN={people}"
    note = (
        f"當天{mark_meaning}（標記 {mark}），具體時段未確認，請於官方頁面確認。Pre-check only: nothing was booked."
        if date_available
        else f"當天{mark_meaning}，請於官方頁面確認。Pre-check only: nothing was booked."
    )
    return {
        "provider": "hotpepper",
        "id": sid,
        "date": args.date,
        "time": wanted,
        "people": people,
        "calendar_mark": mark,
        "calendar_mark_code": mark_code,
        "calendar_mark_meaning": mark_meaning,
        "date_available": date_available,
        "slots": [],
        "slot_available": False if date_available is False else None,
        "availability_status": {True: "date_only", False: "unavailable", None: "unknown"}[date_available],
        **({} if courses_read else {"read_failed": ["courses"]}),
        "form_url": form_url,
        "form": {
            "plans": course_list,
            "reserve_limits": [c["reserve_limit"] for c in course_list if c.get("reserve_limit")],
            "login_required": True,
            "guest_booking_supported": False,
        },
        "note": note,
    }

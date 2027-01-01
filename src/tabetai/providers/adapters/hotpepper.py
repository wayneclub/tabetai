"""Read-only Hot Pepper Gourmet provider (public web/CDP)."""
import argparse
import json
import re
import unicodedata
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from urllib.error import HTTPError

from tabetai.domain.cuisines import cuisine_id, japanese_keyword, japanese_word
from tabetai.domain.ranking import course_meal
from tabetai.domain.seat_days import iso_days
from tabetai.domain.values import clean_html as _clean
from tabetai.domain.values import budget_low, join_address, large_party_feedback
from tabetai.domain.values import utc_now_iso as _utc_now_iso
from tabetai.domain.venue import distance_m
from tabetai.ports.catalog import SearchQuery, VenueCatalog
from tabetai.providers.adapters.course_terms import terms
from tabetai.providers.geography.places import locate
from tabetai.providers.geography.tabelog_areas import PREFECTURES, area_path
from tabetai.providers.transport import web
from tabetai.providers.transport.cooldown import optional

WEB_BASE = "https://www.hotpepper.jp"
ALLOWED_WEB_HOSTS = {"www.hotpepper.jp", "hotpepper.jp"}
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
    "有楽町": "SA11/Y005/X015", "汐留": "SA11/Y005/X021", "日比谷": "SA11/Y005/XA32", "豊洲": "SA11/Y005/XA36",
    "飯田橋": "SA11/Y006/X069", "台場": "SA11/Y007", "お台場": "SA11/Y007", "丸の内": "SA11/Y010/X030",
    "大手町": "SA11/Y010/XA2P", "市ヶ谷": "SA11/Y013/X074", "四ツ谷": "SA11/Y013/XA18", "葛飾": "SA11/Y016",
    "日暮里": "SA11/Y016/X185", "綾瀬": "SA11/Y016/XA44", "小岩": "SA11/Y017/X196", "両国": "SA11/Y017/XA3P",
    "神田": "SA11/Y020/X055", "田町": "SA11/Y025/X080", "目黒": "SA11/Y025/X122", "大崎": "SA11/Y025/XA26",
    "白金": "SA11/Y025/XA29", "原宿": "SA11/Y035/X100", "青山": "SA11/Y035/X105", "広尾": "SA11/Y040/X120",
    "中目黒": "SA11/Y040/X121", "代官山": "SA11/Y040/XA0Y", "赤坂": "SA11/Y045/X125", "溜池": "SA11/Y045/XA13",
    "永田町": "SA11/Y045/XA14", "麻布十番": "SA11/Y045/XA15", "赤羽": "SA11/Y051/X141", "代々木": "SA11/Y055/X155",
    "大久保": "SA11/Y056/X170", "巣鴨": "SA11/Y057/X139", "大塚": "SA11/Y057/X142", "駒込": "SA11/Y057/XA0M",
    "高田馬場": "SA11/Y072/X165", "早稲田": "SA11/Y072/XA0E", "調布": "SA11/Y077/X178", "府中": "SA11/Y077/X182",
    "大井": "SA11/Y080/X216", "国分寺": "SA11/Y088/X223", "国立": "SA11/Y088/XA6Z", "三鷹": "SA11/Y100/X202",
    "西荻窪": "SA11/Y100/XA6V", "町田": "SA11/Y105", "八王子": "SA11/Y110/X220", "横浜中華街": "SA12/Y136/X274",
    "みなとみらい": "SA12/Y136/X277", "桜木町": "SA12/Y136/XAIE", "海老名": "SA12/Y141/X214", "厚木": "SA12/Y141/XAK8",
    "相模原": "SA12/Y142/X215", "湘南": "SA12/Y145", "江の島": "SA12/Y853", "逗子": "SA12/Y856/X885",
    "葉山": "SA12/Y856/XALF", "川口": "SA13/Y131/X262", "浦和": "SA13/Y132/X261", "熊谷": "SA13/Y133/XB13",
    "長瀞": "SA13/Y163/XB23", "飯能": "SA13/Y860/X891", "千葉": "SA14/Y115", "幕張": "SA14/Y115/XBI4",
    "船橋": "SA14/Y120/X243", "市川": "SA14/Y120/XBII", "勝浦": "SA14/Y122/XBK7", "柏": "SA14/Y125/X250",
    "舞浜": "SA14/Y126", "浦安": "SA14/Y126/X244", "成田": "SA14/Y127/XBJV", "鬼怒川": "SA16/Y863/X894",
    "那須": "SA16/Y864/X898", "烏丸御池": "SA22/Y365/X863", "下鴨神社": "SA22/Y430/XE02", "銀閣寺": "SA22/Y430/XE03",
    "河原町": "SA22/Y432", "木屋町": "SA22/Y432/X902", "祇園": "SA22/Y433/X432", "先斗町": "SA22/Y433/X903",
    "嵐山": "SA22/Y434/X868", "稲荷": "SA22/Y437/X436", "宇治": "SA22/Y437/X871", "伏見稲荷": "SA22/Y437/XE0R",
    "福知山": "SA22/Y869/XE12", "亀岡": "SA22/Y869/XE16", "心斎橋": "SA23/Y315/X350", "堺": "SA23/Y350/X400",
    "高槻": "SA23/Y355", "豊中": "SA23/Y360/XEJY", "東大阪": "SA23/Y361/XELO", "箕面": "SA23/Y998/XEKH",
    "神戸元町": "SA24/Y370/XF01", "淡路島": "SA24/Y870", "西宮": "SA24/Y871/X910", "宝塚": "SA24/Y871/XF1L",
    "城崎": "SA24/Y872/X912", "尼崎": "SA24/Y874", "奈良": "SA25/Y949", "岐阜": "SA31/Y810", "大垣": "SA31/Y813/XGID",
    "飛騨市": "SA31/Y879/X925", "中津川": "SA31/Y879/XGII", "多治見": "SA31/Y880/XGIE", "下呂": "SA31/Y988/X926",
    "郡上": "SA31/Y988/XGIK", "恵那": "SA31/Y988/XGIL", "静岡": "SA32/Y230", "伊豆": "SA32/Y848",
    "焼津": "SA32/Y849/XH0H", "藤枝": "SA32/Y849/XH0I", "三島": "SA32/Y997/XH0G", "名古屋伏見": "SA33/Y205/XHI5",
    "栄": "SA33/Y210/X470", "豊田": "SA33/Y223", "岡崎": "SA33/Y875/XHJB", "知多": "SA33/Y992/XHK3",
    "常滑": "SA33/Y995/XHK2", "すすきの": "SA41/Y500", "室蘭": "SA41/Y501/XIIL", "ニセコ": "SA41/Y502/XIIO",
    "稚内": "SA41/Y502/XIIP", "網走": "SA41/Y502/XIIQ", "紋別": "SA41/Y502/XIIX", "根室": "SA41/Y502/XIIY",
    "夕張": "SA41/Y502/XIJJ", "円山公園": "SA41/Y512/XIIC", "旭川": "SA41/Y530", "千歳": "SA41/Y884/X856",
    "苫小牧": "SA41/Y884/X857", "釧路": "SA41/Y885/X940", "北見": "SA41/Y885/XIIK", "気仙沼": "SA53/Y554/X947",
    "塩釜": "SA53/Y554/XK06", "輪島": "SA63/Y882/X931", "七尾": "SA63/Y882/X932", "加賀": "SA63/Y882/X933",
    "小松": "SA63/Y882/XN09", "和倉温泉": "SA63/Y882/XN0A", "河口湖": "SA65/Y936/X692", "富士山": "SA65/Y936/X691", "安曇野": "SA66/Y806",
    "諏訪": "SA66/Y807/XOIA", "小諸": "SA66/Y808/XOI5", "白馬": "SA66/Y808/XOIC", "蓼科": "SA66/Y808/XOID",
    "志賀高原": "SA66/Y808/XOIK", "長野": "SA66/Y939", "上田": "SA66/Y942/X787", "広島": "SA74/Y600",
    "福山": "SA74/Y620", "宮島": "SA74/Y987/XQIQ", "中洲": "SA91/Y705/X703", "天神": "SA91/Y706/X702",
    "北九州": "SA91/Y730", "門司": "SA91/Y730/XTIO", "糸島": "SA91/Y901/XTIZ", "太宰府": "SA91/Y901/XTJ4",
    "那覇": "SA98/Y961", "首里": "SA98/Y961/X718", "首里城": "SA98/Y961/X718", "宮古島": "SA98/Y963/X116",
    "名護": "SA98/Y964/X119",
}
# Areas that the place table only knows by a neighbour, by Tabelog path.
_PATH_DISTRICTS = {"okinawa/A4701/A470101": "Y961", "tokyo/A1315/A131504": "Y026/X281"}


class UnsupportedLookupError(ValueError):
    """Raised when a Hot Pepper area or cuisine page is unavailable."""

    def __init__(self, message: str, *, booking_url: str | None = None, shop_id: str | None = None,
                 reason: str = "no_area"):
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


class OnlineBookingClosed(ValueError):
    """The shop's page is up, but it takes no online bookings now."""


_CALENDAR_MARKS = {
    "◎": ("instant_plenty", "有空位（餘位充足，可即時預約）"),
    "○": ("instant_available", "有空位（可即時預約）"),
    "△": ("limited_seats", "剩少量空位（部分方案或時段需確認）"),
    "□": ("request_only", "可送出預約申請（需店家確認）"),
    "×": ("full", "已滿席"),
    "TEL": ("phone_only", "僅限電話預約"),
    "休": ("closed", "公休日"),
}


_DAY_STATES = {"◎": "open", "○": "open", "△": "few", "×": "full", "休": "closed"}


def describe_calendar_mark(mark: str | None) -> tuple[str, str]:
    """Return (code, human_meaning) for a Hot Pepper calendar mark."""
    key = (mark or "").strip()
    if key in _CALENDAR_MARKS:
        return _CALENDAR_MARKS[key]
    return ("unknown", "日曆沒有這天的資料，是否有位未確認")


def fetch_web(url: str, locale: str = "tw") -> str:
    """Read a public www.hotpepper.jp page."""
    return web.page(url)


def fetch_web_xhr(origin_url: str, target_url: str) -> str:
    """Read a page fragment, such as the seat calendar. It answers 400 without the page it belongs to."""
    return web.page(target_url, cache=False, headers={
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


def _yen(text: str | None) -> int | None:
    """The price in a label, or None when it names none. A course that only holds a seat says 0."""
    found = re.search(r"\d[\d,]*", text or "")
    return (int(found.group().replace(",", "")) or None) if found else None


_SEAT_ONLY = re.compile(r"席のみ|席だけ")


def parse_courses(page: str, shop_id: str | None = None) -> list[dict]:
    """Parse courses from https://www.hotpepper.jp/strJ.../course/ HTML. Each starts at its title."""
    courses: list[dict] = []
    for block in re.split(r'<p[^>]+class=["\'][^"\']*courseCassetteTitle[^"\']*["\'][^>]*>', page)[1:]:
        title, _, rest = block.partition("</p>")
        # Coupons, the next course and the page's side column are not this course.
        rest = re.split(r'class=["\'][^"\']*(?:couponList|reserveBtn|sideContent)\b', rest)[0]
        name = _clean(title)
        if not name:
            continue
        link = re.search(r'href=["\'](/strJ[0-9A-Za-z]{6,}/course_[^"\'/]+/?)["\']', title)
        price = re.search(r'class=["\']priceNumber["\'][^>]*>(.*?)</span>', rest, re.S)
        limit = re.search(r"予約締切：([^<\n]+)", rest)
        photo = re.search(r'src=["\'](https://imgfp\.hotp\.jp/IMGH/[^"\']+)["\']', rest)
        lines = [_clean(line) for line in re.findall(r"<li[^>]*>\s*([^<]*)</li>", rest)]
        summary = " ".join(filter(None, lines))[:300] or None
        cost = _yen(_clean(price.group(1))) if price else None
        code = _course_code(link.group(1)) if link else None
        courses.append({
            **({"plan_id": code} if code else {}),  # a time is checked per course
            "name": name,
            "meal": course_meal(name),
            **({"seat_only": True} if _SEAT_ONLY.search(name) and not cost else {}),
            "price_jpy": cost,
            "summary": summary,
            **terms(name, " ".join(filter(None, lines))),
            "reserve_limit": _clean(limit.group(1)) if limit else None,
            "url": f"{WEB_BASE}{link.group(1)}" if link else canonical_url(shop_id),
            "photo_url": photo.group(1) if photo else None,
        })
    return courses


def _menu_price(text):
    """Preserve labeled ranges, qualifiers and unknowns without inventing an amount."""
    price = _clean(text)
    if not price:
        return {"price_jpy": None}
    result = {"price_text": price, "price_jpy": None}
    match = re.fullmatch(r"\s*(?:[¥￥]\s*)?([\d,]+)\s*(?:円)?\s*(?:[（(](?:税込|税抜|税別)[）)])?\s*", price)
    if match:
        amount = int(match[1].replace(",", ""))
        result.update(price_jpy=amount, currency="JPY")
    elif re.search(r"[¥￥円]", price):
        result["currency"] = "JPY"
        ranged = re.fullmatch(r"\s*(?:[¥￥]\s*)?([\d,]+)\s*円?\s*[~〜～–−-]\s*(?:[¥￥]\s*)?([\d,]+)\s*円?\s*(?:[（(](?:税込|税抜|税別)[）)])?\s*", price)
        if ranged:
            lo, hi = (int(v.replace(",", "")) for v in ranged.groups())
            if lo <= hi:
                result.update(price_min=lo, price_max=hi)
    return result


def parse_menus(page: str, *, source_url=None) -> list[dict]:
    """Parse titled dish rows and their source category from public food/drink/lunch pages."""
    items = []
    category = None
    # The public page uses a sectionSubHeading followed by a list of dish
    # cells. Recommended rows have a separate h3/title and recommendList.
    event = re.compile(r'<h3\b[^>]*class=["\'][^"\']*\bsectionSubHeading\b[^"\']*["\'][^>]*>(?P<category>.*?)</h3>|<h4\b[^>]*class=["\'][^"\']*\btitle\b[^"\']*["\'][^>]*>(?P<title>.*?)</h4>(?P<row>.*?)</li>', re.S)
    for match in event.finditer(page):
        if match["category"] is not None:
            category = _clean(match["category"])
            continue
        # Some menu entries carry a nested icon list *before* their title.
        # Anchor the row at h4, not the first enclosing li close.
        block = match["row"]
        if not (name := _clean(match["title"])):
            continue
        row = _menu_row(block, name, category, source_url)
        if row not in items:
            items.append(row)
    # Recommended items are explicit, priced source rows. Do not conflate
    # promoted descriptions or figures with an item in the same-name list.
    for recommended in re.finditer(r'<ul[^>]*class=["\'][^"\']*\brecommendList\b[^"\']*["\'][^>]*>(.*?)</ul>', page, re.S):
        for match in re.finditer(r'<li\b[^>]*>(.*?)</li>', recommended[1], re.S):
            block = match[1]
            title = re.search(r'<h3[^>]*class=["\'][^"\']*\btitle\b[^"\']*["\'][^>]*>(.*?)</h3>',block,re.S)
            if not title or not (name := _clean(title[1])):
                continue
            row = _menu_row(block, name, "おすすめ", source_url)
            if row.get("price_text") and not any(i["name"] == name and i.get("price_text") == row["price_text"] for i in items):
                items.append(row)
    return items


def _menu_row(block, name, category, source_url):
    def field(cls):
        found = re.search(r'<p[^>]*class=["\'][^"\']*\b' + cls + r'\b[^"\']*["\'][^>]*>(.*?)</p>', block, re.S)
        return _clean(found[1]) if found else None
    row = {"name": name, **_menu_price(field("price")), "desc": field("text")}
    if category:
        row["section"] = category
    if source_url:
        row["source_url"] = source_url
    return row


def _advertised_menu_links(page, sid):
    if not sid:
        return []
    return [f"{WEB_BASE}/str{sid}/{kind}/" for kind in ("food", "drink", "lunch")
            if re.search(r'href=["\'](?:https://www\.hotpepper\.jp)?/str'+re.escape(sid)+r'/'+kind+r'/["\']', page)]


def parse_calendar(page: str) -> dict[str, str]:
    """Parse /CSP/psi060/ajaxCalendar HTML into {YYYYMMDD: mark}."""
    marks: dict[str, str] = {}
    for m in re.finditer(
        r'RDT=(\d{8})(?:&amp;|&|["\'])[^>]*>.*?<p class=["\']cellMark["\']>(.*?)</p>',
        page,
        re.S | re.I,
    ):
        marks[m.group(1)] = _clean(m.group(2))
    # Days that cannot be booked online (TEL, ×, 休) have no link, only their number under the month's title.
    month = None
    for m in re.finditer(
        r"(\d{4})年\s*(\d{1,2})月|cellNumber[^>]*>\s*(\d{1,2})\s*</p>\s*<p class=[\"']cellMark[^>]*>(.*?)</p>", page, re.S
    ):
        if m.group(1):
            month = m.group(1) + m.group(2).zfill(2)
        elif month and _clean(m.group(4)):
            marks.setdefault(month + m.group(3).zfill(2), _clean(m.group(4)))
    return marks


def _course_code(plan_id: str | None) -> str | None:
    """Normalize a Hot Pepper course identifier (e.g. 'course_cnod01', 'cnod01', or 'd01') to CN."""
    if not plan_id:
        return None
    raw = str(plan_id).strip().strip("/")
    m = re.search(r"course_cno([A-Za-z0-9]+)", raw)
    if m:
        return m.group(1)
    if raw.startswith("cno") and len(raw) > 3:
        return raw[3:]
    return raw if re.fullmatch(r"[A-Za-z0-9]+", raw) else None


def parse_selectable_times(payload: str) -> list[str]:
    """Parse /CSP/psi010/ajaxChangeCalendarDate JSON into selectable HH:MM strings."""
    try:
        data = json.loads(payload)
    except (TypeError, ValueError):
        return []
    items = data.get("reserveTimeList") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []
    seen: list[str] = []
    for item in items:
        if not isinstance(item, dict) or not item.get("value"):
            continue
        label = _clean(str(item.get("label") or ""))
        if re.fullmatch(r"\d{2}:\d{2}", label) and label not in seen:
            seen.append(label)
    return seen


def _nearby_times(wanted: str, available: list[str], *, window_minutes: int = 60, limit: int = 4) -> list[str]:
    """Pick up to `limit` valid times near `wanted`, preferring 30-min steps within `window_minutes`."""
    if not re.fullmatch(r"\d{2}:\d{2}", wanted or ""):
        return []
    wh, wm = map(int, wanted.split(":"))
    target = wh * 60 + wm
    ranked: list[tuple[tuple[int, int, int], str]] = []
    for cand in available:
        if cand == wanted or not re.fullmatch(r"\d{2}:\d{2}", cand):
            continue
        ch, cm = map(int, cand.split(":"))
        diff = (ch * 60 + cm) - target
        if 0 < abs(diff) <= window_minutes:
            ranked.append(((abs(diff) % 30 != 0, abs(diff), diff), cand))
    ranked.sort(key=lambda item: item[0])
    return sorted(cand for _, cand in ranked[:limit])


def parse_course_stock(page: str) -> dict:
    """Parse /CSP/imrCourseCalendar/ajaxCourseFullDateStock HTML for one date, time, and course."""
    instant = 'class="reservationBtn"' in page or "class='reservationBtn'" in page
    request = 'class="requestBtn"' in page or "class='requestBtn'" in page
    seats = [
        _clean(s) for s in re.findall(r'class=["\']seatTypeName["\'][^>]*>(.*?)</span>', page, re.S | re.I)
        if _clean(s)
    ]
    link_m = re.search(
        r'href=["\'](https://www\.hotpepper\.jp/strJ[0-9A-Za-z]{6,}/yoyaku/reserve/[^"\']+)["\'][^>]*class=["\']reservationBtn["\']',
        page,
        re.S | re.I,
    )
    return {
        "instant_available": instant,
        "request_available": request,
        "seats": list(dict.fromkeys(seats)),
        "reserve_url": link_m.group(1) if link_m else None,
    }


def _list_price(kind: str, card: str) -> str | None:
    """A card's own usual spend for a meal, 3001～4000円, in the wording every list shares."""
    found = re.search(rf'<p[^>]+class="{kind}"[^>]*>([^<]*)</p>', card)
    low, to, high = re.sub(r"[円,\s]", "", found.group(1)).replace("〜", "～").partition("～") if found else ("", "", "")
    if not re.fullmatch(r"\d*", low + high) or not int(low or high or 0):
        return None
    return to.join(f"JPY {int(price):,}" if price else "" for price in (low, high))


def parse_photo_slide(xml_text: str) -> list[str]:
    """Extract high-resolution HTTPS photo URLs from Hot Pepper's store_photo_slide XML."""
    photos: list[str] = []
    seen: set[str] = set()
    for match in re.finditer(r"<photo>\s*(https://imgfp\.hotp\.jp/[^<\s]+)\s*</photo>", xml_text or "", re.I):
        url = match.group(1).strip()
        if url not in seen:
            seen.add(url)
            photos.append(url)
    return photos


def parse_web_search(page: str, *, limit: int = 10) -> list[dict]:
    """Parse shop cards from www.hotpepper.jp search / area listing HTML."""
    # Banner links wrap scripts, whose text is not a shop name.
    page = re.sub(r"<script\b.*?</script>", "", _results_only(page), flags=re.S | re.I)
    checked_at = _utc_now_iso()
    rows: list[dict] = []
    seen: set[str] = set()
    # Each card starts with its cuisine and district, such as 焼肉・ホルモン｜上野.
    labels = [(m.start(), _clean(m.group(1))) for m in re.finditer(r'class="parentGenreName">([^<]+)<', page)]
    cards = [(m.start(), m.group(1), m.group(2)) for m in re.finditer(
        r'class="shopDetailTop[^>]*?(?:data-lat="([\d.]+)" data-lon="([\d.]+)")?>', page)]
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
        card = next((c for c in reversed(cards) if c[0] < m.start()), None)
        # A label belongs to one shop only: another shop's link in between ends it.
        own = district and not (set(re.findall(r'/str(J[0-9A-Za-z]{6,})/', between)) - {sid})
        # Its prices follow its name, before the next card.
        after = min((at for at, _ in labels if at > m.start()), default=len(page))
        after = min([after, *(c[0] for c in cards if c[0] > m.start())])
        lunch, dinner = (_list_price(kind, page[m.end():after]) if own else None
                         for kind in ("lunchBudget", "dinnerBudget"))
        rows.append({
            "provider": "hotpepper",
            "id": sid,
            "provider_id": f"hotpepper:{sid}",
            "name": name,
            "url": canon,
            "booking_url": canon,
            "area_genre": f"{district} / {cuisine}" if own else None,
            "geo": {"lat": float(card[1]), "lng": float(card[2])} if card and card[1] else None,
            "rating": None,
            "reviews": None,
            "budget_lunch": lunch,
            "budget_dinner": dinner,
            "budget_lunch_low": budget_low(lunch),
            "available_times": [],
            "online_booking": True,
            "checked_at": checked_at,
            "hero_photo_url": photo_m.group(1) if photo_m else None,
            "hero_photo_urls": [photo_m.group(1)] if photo_m else [],
        })
        if len(rows) >= limit:
            break
    return rows


def parse_reports(page: str) -> list[dict]:
    """The five guest reviews on one page of a shop's review list, newest first."""
    found = []
    for block in page.split('<div class="reportCassette">')[1:]:
        text = re.search(r'class="reportText">.*?<span class="text">(.*?)</span>', block, re.S)
        score = re.search(r'class="starRatingValue">\s*([\d.]+)', block)
        visit = re.search(r"来店日：\s*(20\d\d)/(\d{1,2})", block) or re.search(r'data-report-id="(20\d\d)(\d\d)', block)
        author = re.search(r"/gourmetnotes/(\w+)/", block)
        found.append({
            "title": None,
            "rating": float(score[1]) if score else None,
            "visit": f"{visit[1]}/{visit[2]}" if visit else None,
            "excerpt": _clean(text[1]) if text else "",
            "author": author[1] if author else None,
        })
    return found


def rating_counts(page):
    group = re.search(r'<ul class="ratingDistribution">(.*?)</ul>', page, re.S)
    if group:
        pairs = re.findall(r'class="ratingScore">([1-5])</span>[^<]*(?:(?!</li>).)*?class="ratingCount">([0-9,]+)件<', group[1], re.S)
        if len(pairs) == len(dict(pairs)) == 5:
            return {star: int(value.replace(",", "")) for star, value in pairs if value.replace(",", "").isdigit()}


def parse_web_detail(page: str, url: str) -> dict:
    """Parse restaurant detail from www.hotpepper.jp/strJ.../ HTML."""
    sid = hotpepper_id(url)
    canon = canonical_url(sid or url) or url
    checked_at = _utc_now_iso()
    info: dict = {
        "review_counts_by_rating": rating_counts(page),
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
        "menu": [],
        "menu_links": _advertised_menu_links(page, sid),
        "menu_status": "unavailable",
        "reviews_recent": [],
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
            info["address"] = join_address(*map(addr.get, ("addressRegion", "addressLocality", "streetAddress")))
        elif isinstance(addr, str):
            info["address"] = _clean(addr) or None
        geo = data.get("geo") or {}
        if isinstance(geo, dict) and geo.get("latitude") is not None and geo.get("longitude") is not None:
            info["geo"] = {"lat": geo["latitude"], "lng": geo["longitude"]}
        agg = data.get("aggregateRating") or {}
        if isinstance(agg, dict):
            if agg.get("ratingValue") is not None:
                try:
                    info["rating"] = float(agg["ratingValue"])
                except (TypeError, ValueError):
                    pass
            if agg.get("reviewCount") is not None:
                try:
                    info["reviews"] = int(str(agg["reviewCount"]).replace(",", ""))
                except (TypeError, ValueError):
                    pass
        recent: list[dict] = []
        for rev in data.get("review") or []:
            if not isinstance(rev, dict):
                continue
            body = _clean(rev.get("reviewBody"))
            if not body:
                continue
            author = rev.get("author")
            author_name = _clean(author.get("name")) if isinstance(author, dict) else _clean(author) if isinstance(author, str) else None
            rr = rev.get("reviewRating")
            try:
                rval = float(rr["ratingValue"])
            except (KeyError, TypeError, ValueError):
                rval = None
            recent.append({
                "author": author_name or None,
                "date": rev.get("datePublished"),
                "rating": rval,
                "excerpt": body[:240],
            })
            if len(recent) >= 5:
                break
        info["reviews_recent"] = recent
        info["reviews_read"] = [{**x, "title": None, "visit": x["date"]} for x in recent[:3]]
        break

    if not info["telephone"]:
        # Many pages keep the number only in the data of the phone button.
        button = re.search(r"SHOW_MODAL\.init\([^{]*\{[^}]*?\btel\s*:\s*'(0[\d-]{9,12})'", page)
        info["telephone"] = button.group(1) if button else None

    table: dict[str, str] = {}
    for tm in re.finditer(r"<tr[^>]*>\s*<th[^>]*>(.*?)</th>\s*<td[^>]*>(.*?)</td>", page, re.S | re.I):
        k, v = _clean(tm.group(1)), _clean(tm.group(2))
        if k and v and v not in ("－", "-", "―") and k not in table:
            table[k] = v
    if not info["address"] and table.get("住所"):
        info["address"] = table["住所"]
    info["access"] = table.get("アクセス")
    info["hours"] = table.get("営業時間")
    info["closed"] = table.get("定休日")
    if not info["budget"]:
        info["budget"] = table.get("予算詳細") or table.get("予算")
        info["budget_dinner"] = info["budget"]
    info["seats"] = table.get("総席数")
    info["private_room"] = table.get("個室")
    drinks = table.get("飲み放題")
    info["drink_plans"] = f"飲み放題 {drinks}" if drinks and not drinks.startswith("なし") else drinks
    info["non_smoking"] = table.get("禁煙・喫煙")
    info["counter"] = table.get("カウンター")
    info["children"] = table.get("お子様連れ")
    if table.get("料金備考"):
        info["service_charge_note"] = table["料金備考"]
    pay_parts = [f"{k}: {table[k]}" for k in ("クレジットカード", "電子マネー", "QRコード決済") if table.get(k)]
    if pay_parts:
        info["payment_methods"] = " / ".join(pay_parts)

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


# What it prints for each group. A kind (g042, sushi) is named by its page alone: the shop says only 和食.
_GROUP_LABELS = {"G001": "居酒屋", "G004": "和食", "G005": "洋食", "G006": "イタリアン", "G007": "中華", "G008": "焼肉",
                 "G009": "アジア", "G014": "カフェ", "G016": "お好み焼き"}


def _of_kind(row, page):
    """On the page of a kind, under the group it belongs to. A dish page (MT) says only that the dish is served."""
    group, _, kind = page.partition("/")
    label = (row.get("area_genre") or "").rsplit(" / ", 1)[-1]
    return kind.startswith("g") and label.startswith(_GROUP_LABELS.get(group, "\0"))


CITY_M = 2000  # how far a district may be from the centre of the city it stands for


@lru_cache(maxsize=32)
def _nearest_district(code, point):
    """The district at the centre of a city that has no page of its own: 天神 for 福岡."""
    centre = dict(zip(("lat", "lng"), point))
    away = [(distance_m({"lat": at.point[0], "lng": at.point[1]}, centre), page) for name, page in _DISTRICTS.items()
            if page.startswith(code + "/") and (at := locate(name)) and at.point and not at.near]
    metres, page = min(away, default=(None, None))
    return "/".join(page.split("/")[:2]) if page and metres <= CITY_M else None  # the whole district, not one block


def _resolve_area(area: str | None) -> tuple[str, str | None, dict]:
    """(area code path, place name to add to the text, what that covers)."""
    path = area_path(area)
    prefecture = (path or "").split("/")[0]
    if prefecture not in _PREFECTURE_SA:
        raise UnsupportedLookupError(
            f"Hot Pepper has no area for {area!r}; ask for a city, station or prefecture." if area
            else "Hot Pepper search needs an area.", reason="no_area")
    code, place = _PREFECTURE_SA[prefecture], locate(area)
    if path in _PATH_DISTRICTS:
        return f"{code}/{_PATH_DISTRICTS[path]}", None, {"name": area.strip(), "wider_than_asked": False}
    if place and place.near != place.name:  # else only a neighbour is known, and it may be far away
        names = [place.name] + ([place.name + "駅"] if path.count("/") == 2 else [])
        district = next((_DISTRICTS[n] for n in names if _DISTRICTS.get(n, "").startswith(code + "/")), None)
        if district:
            return district, None, {"name": place.name, "wider_than_asked": False}
        if path.count("/") == 1 and place.point and (district := _nearest_district(code, place.point)):
            return district, None, {"name": place.name, "wider_than_asked": False}
        if place.name != PREFECTURES[prefecture][0]:  # 福岡 as text would match the whole prefecture
            return code, place.name, {"name": place.name, "wider_than_asked": False}
    return code, None, {"name": PREFECTURES[prefecture][0], "wider_than_asked": path != prefecture}


# Hot Pepper's own pages: a cuisine, a kind within it, or places of that cuisine serving a dish (MT).
# Left out: buffet, and deep-fried skewers, whose page also holds grilled ones.
_GENRE_PAGES = {
    "izakaya": "G001", "seafood": "G001/g012", "washoku": "G004", "sushi": "G004/g042", "yakitori": "G004/g046",
    "nabe": "G004/g047", "shabu": "G004/MT00045", "sukiyaki": "G004/MT00046", "udon": "G004/MT00047",
    "soba": "G004/MT00048", "motsunabe": "G004/MT00056", "tonkatsu": "G004/MT00069", "unagi": "G004/MT00070",
    "tempura": "G004/MT00071", "crab": "G004/MT00016", "curry": "G005/g052", "teppanyaki": "G005/g053",
    "steak": "G005/MT00086", "hamburg_steak": "G005/MT00087", "italian": "G006/g060", "bistro": "G006/g154",
    "chinese": "G007", "gyoza": "G007/MT00123", "yakiniku": "G008", "jingisukan": "G008/MT00139",
    "churrasco": "G010/MT00174", "bar": "G012", "cocktail_bar": "G012", "whisky_bar": "G012", "ramen": "G013", "cafe": "G014/g140", "dessert": "G014/g141",
    "hamburger": "G015/MT00184", "okonomiyaki": "G016/g150", "monjayaki": "G016/g161", "korean": "G017",
    "oden": "MT00073", "robatayaki": "MT00009", "fugu": "MT00036", "oyster": "MT00023", "kappo": "MT00035",
    "kaisendon": "MT00043", "horumon": "G008/g082", "mizutaki": "MT00057", "chanko": "MT00058", "okinawan": "MT00013",
    "obanzai": "MT00083", "tofu": "MT00040", "takoyaki": "MT00189", "yakisoba": "MT00191", "champon": "MT00147",
    "tsukemen": "MT00202", "yoshoku": "G005", "omurice": "MT00091", "french": "G006/g061", "pasta": "MT00094",
    "pizza": "MT00095", "sichuan": "G007/g071", "cantonese": "G007/g070", "shanghai": "G007/g072", "beijing": "G007/g073",
    "dimsum": "MT00121", "indian": "G009/g091", "soup_curry": "MT00090", "gibier": "MT00194", "creative": "G003",
    "cake": "MT00179", "pancakes": "MT00178", "karaage": "MT00004", "sashimi": "MT00020",
    "gyutan": "MT00144",  # sold by grills, Japanese restaurants and izakaya alike
}


@lru_cache(maxsize=1)
def _dish_pages():
    """Its own dish categories by name, as linked from its cuisine pages: 親子丼 is MT00082."""
    table = json.loads(Path(__file__).with_name("hotpepper_dishes.json").read_text(encoding="utf-8"))
    # One page may cover two names, and a food may be filed as its cooking: カキ料理・オイスター.
    parts = {part: code for name, code in table.items() for part in (name, *name.split("・"))}
    foods = {part.removesuffix("料理"): code for part, code in parts.items() if re.fullmatch("[ァ-ー]+料理", part)}
    return {unicodedata.normalize("NFKC", part).casefold(): code for part, code in {**foods, **parts}.items()}


# Each block of results starts with this heading. A short list is followed by a second block of
# other places, and every list by recommendations.
_RESULTS = re.compile(r"<h\d[^>]*>(?:(?!</h\d>).)*グルメ・クーポン情報(?:(?!</h\d>).)*</h\d>", re.S)


def _results_only(page: str) -> str:
    blocks = _RESULTS.split(page)
    return re.split(r'<div[^>]+class="recommendWrap', blocks[1] if len(blocks) > 1 else page)[0]


_HP_BUDGET_STEPS = (501, 1001, 1501, 2001, 3001, 4001, 5001, 7001, 10001, 15001, 20001, 30001)
_HP_SCENES = {
    "date": "sit1",
    "friends": "sit3",
    "family": "sit4",
    "business": "sit5",
    "solo": "sit6",
    "group": "sit8",
    "anniversary": "sit10",
}


def _hp_search_params(query: SearchQuery) -> list[tuple[str, str]]:
    """Build real Hot Pepper /CSP/psh010/doBasic filter parameters."""
    params: list[tuple[str, str]] = []
    if query.budget_min is not None:
        step = max((s for s in _HP_BUDGET_STEPS if s <= query.budget_min), default=_HP_BUDGET_STEPS[0])
        params.append(("CBF", str(step)))
    bmax = query.budget_max if query.budget_max is not None else query.max_lunch_budget
    if bmax is not None:
        step = min((s for s in _HP_BUDGET_STEPS if s >= bmax), default=_HP_BUDGET_STEPS[-1])
        params.append(("CBT", str(step)))
    if query.meal == "lunch" or (query.max_lunch_budget is not None and not query.meal):
        params.append(("SLB", "1"))
    elif query.meal == "dinner":
        params.append(("SLB", "0"))
    if query.non_smoking is True:
        params.append(("SMK", "1"))
    elif query.non_smoking is False:
        params.append(("SMK", "3"))
    for enabled, code in (
        (query.ayce_drink, "U002"),
        (query.ayce_food, "U003"),
        (query.private_room, "U004"),
        (query.counter, "U033"),
        (query.card_accepted, "U012"),
    ):
        if enabled:
            params.append(("FCS", code))
    if query.scene and query.scene in _HP_SCENES:
        params.append(("SIT", _HP_SCENES[query.scene]))
    elif query.kid_friendly:
        params.append(("SIT", "sit4"))
    if query.vacancy_date:
        params.append(("RDT", query.vacancy_date.replace("-", "")[:8]))
        if query.people:
            params.append(("RPN", str(int(query.people))))
        if query.vacancy_time:
            params.append(("RTM", query.vacancy_time.replace(":", "")[:4]))
    return params


class HotPepperCatalog:
    """Read-only Hot Pepper Gourmet adapter implementing VenueCatalog."""

    accepts_preferences = True

    lists_times = False  # the calendar marks days only

    menus_apart = True  # the dishes have their own page, read only when the courses are not enough
    courses_apart = True  # so do the courses, which can load while the host decides

    # Lists add slogans to a name (… イカ活造りと個室). The page has the plain one.
    list_names_inexact = True

    def __init__(
        self,
        *,
        timeout: float = 25.0,
        web_fetch_fn=None,
        web_xhr_fn=None,
    ):
        self._timeout = timeout
        self._web_fetch = web_fetch_fn or fetch_web
        self._web_xhr = web_xhr_fn or fetch_web_xhr
        self.area_searched = None  # set by a web search

    @property
    def supports_direct_lookup(self) -> bool:
        return True

    @staticmethod
    def restaurant_id(url: str) -> str | None:
        return hotpepper_id(url)

    @staticmethod
    def booking_link(url: str, locale: str = "tw") -> str | None:
        return booking_url(url, locale)

    def _list(
        self,
        code: str,
        words: list[str],
        locale: str,
        count: int,
        *,
        extra_params: list[tuple[str, str]] = (),
        page: int = 1,
    ) -> list[dict]:
        url = f"{WEB_BASE}/{code}/" + (f"bgn{page}/" if page > 1 else "")
        if words or extra_params:
            fields = list(zip(("SA", "MA", "SMA"), code.split("/")))
            pairs: list[tuple[str, str]] = []
            if words:
                pairs.append(("FWT", " ".join(words)))
            pairs.extend(fields)
            pairs.extend(extra_params)
            url = f"{WEB_BASE}/CSP/psh010/doBasic?" + urllib.parse.urlencode(pairs)
        return parse_web_search(self._web_fetch(url, locale), limit=count)

    def search(self, query: SearchQuery) -> list[dict]:
        count = max(1, min(int(query.limit or 10), 100))
        code, place, self.area_searched = _resolve_area(query.area)
        words = [t for t in (japanese_keyword(query.keyword), japanese_word(query.genre)) if t]
        extra = _hp_search_params(query)
        page = max(1, int(query.start_page or 1))
        rows = self._list(code, [place, *words] if place else words, query.locale, count, extra_params=extra, page=page)
        if place and not rows:  # no shop mentions the place: look across the prefecture, and say so
            self.area_searched = {"name": PREFECTURES[area_path(query.area).split("/")[0]][0],
                                  "wider_than_asked": True}
            rows = self._list(code, words, query.locale, count, extra_params=extra, page=page)

        if query.vacancy_date:
            people = int(query.people or 2)
            for row in rows[:5]:
                row["available_times"], _ = optional(lambda: self.availability_slots(
                    row, query.vacancy_date, people, query.locale, target_time=query.vacancy_time), [])
        return rows

    def listing(self, query: SearchQuery) -> list[dict]:
        """One request for a combined search."""
        return self.listing_page(query, 1)[0]

    def listing_page(self, query: SearchQuery, page: int) -> tuple[list[dict], int]:
        """One page of an area and cuisine list, and the number of its last page."""
        code, place, searched = _resolve_area(query.area)
        genre = _GENRE_PAGES.get(cuisine_id(query.genre))
        if place or ("/" not in code and searched["wider_than_asked"]):
            raise UnsupportedLookupError(f"Hot Pepper has no district page for {query.area!r}.", reason="no_area")
        if not query.genre and not query.keyword and "/" in code:
            # The district page itself lists no shops. This is its link to those with online booking.
            # One page only: broad searches must not start a pagination crawl.
            return parse_web_search(self._web_fetch(f"{WEB_BASE}/{code}/net1/", query.locale), limit=100), 1
        if not genre or query.keyword:
            raise UnsupportedLookupError(f"Hot Pepper has no page for {query.genre!r}.", reason="no_cuisine")
        html = self._web_fetch(f"{WEB_BASE}/{code}/{genre}/" + (f"bgn{page}/" if page > 1 else ""), query.locale)
        count = re.search(r"\d+/(\d+)ページ", html)
        rows = [{**row, "genre_listed": True, **({"word_listed": True} if _of_kind(row, genre) else {})}
                for row in parse_web_search(html, limit=100)]
        return rows, int(count.group(1)) if count else page

    def dish_listing(self, query: SearchQuery) -> list[dict]:
        """Shops of the area that Hot Pepper itself files under the dish. One page, and none without a category."""
        pages = _dish_pages()
        page = next((pages[key] for name in query.dish if (key := unicodedata.normalize("NFKC", name).casefold()) in pages), None)
        code, place, _ = _resolve_area(query.area)
        if not page or place or "/" not in code:
            return []
        html = self._web_fetch(f"{WEB_BASE}/{code}/{page}/", query.locale)
        return [{**row, "dish_listed": True} for row in parse_web_search(html, limit=100)]

    def identity(self, row: dict, locale: str = "tw") -> dict:
        """Identity and reusable facts from the shop page alone, to prove a match."""
        page = parse_web_detail(self._web_fetch(canonical_url(row["url"]), locale), row["url"])
        return page

    # The shop page has the three newest reviews, and requests to one site are spaced out, so one more page is enough.
    review_list = 3, 2
    reviews_on_page = True

    def review_pages(self, venue: dict) -> int:
        return 1

    def reviews_on(self, venue: dict, locale: str, page: int) -> list[dict]:
        place = f"list_{5 * (page - 1) + 1}/" if page > 1 else ""
        html = self._web_fetch(f"{canonical_url(venue['url']).rstrip('/')}/report/{place}", locale)
        rows = parse_reports(html)
        if rows and page == 1 and (bins := rating_counts(html)):
            rows[0]["review_counts_by_rating"] = bins
        return rows

    def detail(self, url: str, locale: str = "tw", *, with_menu: bool = True) -> dict:
        sid = hotpepper_id(url)
        if not sid:
            raise ValueError("detail needs an official Hot Pepper Gourmet restaurant URL")
        canon = canonical_url(sid)
        venue = {"id": sid, "url": canon}
        # All three pages depend only on sid; overlap their network waits (host pacing still spaces starts).
        with ThreadPoolExecutor(max_workers=3 if with_menu else 2) as ex:
            page_fut = ex.submit(self._web_fetch, canon, locale)
            courses_fut = ex.submit(lambda: optional(lambda: self.courses(venue, locale), []))
            food_fut = (ex.submit(self._read_food_page, sid, locale) if with_menu else None)
            page = page_fut.result()
            info = parse_web_detail(page, canon)
            info["courses"], courses_read = courses_fut.result()
            menus, menu_read = (optional(lambda: self._menu_pages(sid, locale, info, food_fut.result()), {})
                                if food_fut else ({}, True))
            if menus:
                info.update(menus)
            elif with_menu:
                info["menu_status"] = "unavailable"
        failed = [part for part, read in (("courses", courses_read), ("menu", menu_read)) if not read]
        if failed:
            info["read_failed"] = failed
        info["course_count"] = len(info["courses"])
        return info

    def courses(self, venue: dict, locale: str = "tw") -> list[dict]:
        sid = venue.get("id") or hotpepper_id(venue.get("url"))
        if not sid:
            return []
        html = self._web_fetch(f"{WEB_BASE}/str{sid}/course/", locale)
        return parse_courses(html, sid)

    def menu_detail(self, url: str, locale: str = "tw") -> dict:
        sid = hotpepper_id(url)
        if not sid:
            raise ValueError("detail needs an official Hot Pepper Gourmet restaurant URL")
        canon = canonical_url(sid)
        # The shop may advertise drink/lunch pages that its food page does not.
        with ThreadPoolExecutor(max_workers=2) as ex:
            food = ex.submit(self._read_food_page, sid, locale)
            info = parse_web_detail(self._web_fetch(canon, locale), canon)
            info.update(self._menu_pages(sid, locale, info, food.result()))
        return info

    def _read_food_page(self, sid, locale):
        return optional(lambda: self._web_fetch(f"{WEB_BASE}/str{sid}/food/", locale), "")

    def menus(self, venue: dict, locale: str = "tw", info: dict | None = None) -> dict:
        sid = venue.get("id") or hotpepper_id(venue.get("url"))
        if not sid:
            return {"menu": []}
        return self._menu_pages(sid, locale, info, self._read_food_page(sid, locale))

    def _menu_pages(self, sid, locale, info, food_result):
        root = f"{WEB_BASE}/str{sid}/"
        food_url = root+"food/"
        html, food_read = food_result
        advertised = set(_advertised_menu_links(html, sid)) | set((info or {}).get("menu_links") or [])
        urls = list(dict.fromkeys([food_url, *(_advertised_menu_links(html, sid)),
                                   *((info or {}).get("menu_links") or [])]))
        urls = [u for u in urls if u in {root+"food/", root+"drink/", root+"lunch/"}]
        material = {"menu": parse_menus(html, source_url=food_url), "menu_links": urls,
                    "menu_url": food_url, "_menus_deferred": False, "menu_scope": "listed_items"}
        reads = [food_read and (bool(material["menu"]) or food_url not in advertised)]
        for url, field in ((root+"drink/", "drink_menu"), (root+"lunch/", "lunch_menu")):
            if url not in urls:
                continue
            page, read = optional(lambda: self._web_fetch(url, locale), "")
            material[field] = parse_menus(page, source_url=url)
            # A successfully fetched but empty advertised page does not prove
            # that its menu has no items; preserve the unconfirmed source link.
            reads.append(read and bool(material[field]))
        has_rows = any(material.get(key) for key in ("menu", "drink_menu", "lunch_menu"))
        material["menu_status"] = "loaded" if all(reads) and has_rows else "partial" if has_rows else "unavailable"
        if not all(reads) and not has_rows:
            material["_menu_failed"] = True
        return material

    def selected_menu(self, venue: dict, locale: str = "tw", info: dict | None = None) -> dict:
        """The explicit selected-detail read already loaded the advertised menu pages."""
        if info and info.get("_menus_deferred") is False and "menu_status" in info:
            return {key: info[key] for key in ("menu", "drink_menu", "lunch_menu", "menu_url", "menu_links",
                    "menu_status", "menu_scope", "_menus_deferred", "_menu_failed") if key in info}
        return self.menus(venue,locale,info)

    def telephone(self, venue: dict, locale: str = "tw") -> str | None:
        """The number from the shop's own phone page, for shop pages that leave it out. One request."""
        sid = venue.get("id") or hotpepper_id(venue.get("url"))
        page = self._web_fetch(f"{WEB_BASE}/str{sid}/tel/", locale) if sid else ""
        found = re.search(r'class="telephoneNumber">\s*(0[\d-]{9,12})\s*<', page)
        return found.group(1) if found else None

    def calendar_marks(
        self,
        venue: dict,
        day: str,
        people=2,
        *,
        target_time: str | None = None,
    ) -> dict[str, str]:
        """Fetch {YYYYMMDD: mark} map for the month from ajaxCalendar (optionally filtered by RTM)."""
        sid = venue.get("id") or hotpepper_id(venue.get("url"))
        if not sid:
            return {}
        cdt = day.replace("-", "")[:6]
        rtm = (
            target_time.replace(":", "")[:4]
            if target_time and re.fullmatch(r"\d{2}:\d{2}", target_time)
            else ""
        )
        params = urllib.parse.urlencode({"CDT": cdt, "RPN": str(int(people or 2)), "RTM": rtm, "SP": sid})
        cal_url = f"{WEB_BASE}/CSP/psi060/ajaxCalendar?{params}"
        try:
            html = self._web_xhr(f"{WEB_BASE}/str{sid}/yoyaku/", cal_url)
        except HTTPError as error:
            if error.code == 400 and rtm:  # a time this shop does not take; its days can still be read
                return self.calendar_marks(venue, day, people)
            if error.code == 404:  # its page says that it takes no online bookings now
                raise OnlineBookingClosed("This shop takes no online bookings now.") from error
            raise
        return parse_calendar(html)

    def calendar_mark(
        self,
        venue: dict,
        day: str,
        people=2,
        *,
        target_time: str | None = None,
    ) -> str | None:
        """Fetch date-level (or time-filtered via RTM) availability mark from ajaxCalendar."""
        rdt = day.replace("-", "")[:8]
        return self.calendar_marks(venue, day, people, target_time=target_time).get(rdt)

    def selectable_times(
        self,
        venue: dict,
        day: str,
        course_code: str | None = None,
    ) -> list[str]:
        """Fetch selectable HH:MM times for a date (and optional course) via ajaxChangeCalendarDate."""
        sid = venue.get("id") or hotpepper_id(venue.get("url"))
        if not sid:
            return []
        rdt = day.replace("-", "")[:8]
        cn = _course_code(course_code)
        params_dict = {"SP": sid, "RDT": rdt}
        if cn:
            params_dict["CN"] = cn
            origin = f"{WEB_BASE}/str{sid}/course_cno{cn}/?RDT={rdt}"
        else:
            origin = f"{WEB_BASE}/str{sid}/yoyaku/"
        params = urllib.parse.urlencode(params_dict)
        payload = self._web_xhr(origin, f"{WEB_BASE}/CSP/psi010/ajaxChangeCalendarDate?{params}")
        return parse_selectable_times(payload)

    def course_time_stock(
        self,
        venue: dict,
        day: str,
        target_time: str,
        people=2,
        course_code: str | None = None,
    ) -> dict | None:
        """Check exact date+time+course seat availability via ajaxCourseFullDateStock."""
        sid = venue.get("id") or hotpepper_id(venue.get("url"))
        cn = _course_code(course_code)
        if not sid or not cn or not re.fullmatch(r"\d{2}:\d{2}", target_time or ""):
            return None
        rdt = day.replace("-", "")[:8]
        rtm = target_time.replace(":", "")[:4]
        origin = f"{WEB_BASE}/str{sid}/course_cno{cn}/rpn{int(people or 2)}/?RDT={rdt}&RTM={rtm}"
        params = urllib.parse.urlencode({"SP": sid, "RDT": rdt, "CN": cn, "RTM": rtm, "RPN": str(int(people or 2))})
        html = self._web_xhr(origin, f"{WEB_BASE}/CSP/imrCourseCalendar/ajaxCourseFullDateStock?{params}")
        return parse_course_stock(html)

    def availability_slots(
        self,
        venue: dict,
        day: str,
        people,
        locale: str = "tw",
        *,
        target_time: str | None = None,
    ) -> list[str]:
        """Hot Pepper ajaxCalendar reports date-level marks only; use course_time_stock() for a single course/time."""
        self.calendar_mark(venue, day, people)
        return []

    def seat_state(self, venue: dict, day: str, people, locale: str, time: str | None = None) -> str | None:
        """What is known about a seat at that time, or None when only the shop's page can tell."""
        found = booking_check(argparse.Namespace(url=venue["url"], date=day, time=time, people=people, locale=locale), catalog=self)
        status = found["availability_status"]
        if status == "unavailable":
            return "sold_out" if found["calendar_mark"] == "×" else "no_booking_day"
        # A shop that is closed here ("unsupported") may still sell on another platform.
        return {"available": "open", "not_open_yet": "not_open_yet", "phone_only": "no_booking_day"}.get(status)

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
        if detail is not None:
            info = dict(detail)
        elif defer_courses:
            sid = hotpepper_id(venue["url"])
            if not sid:
                raise ValueError("detail needs an official Hot Pepper Gourmet restaurant URL")
            canon = canonical_url(sid)
            info = parse_web_detail(self._web_fetch(canon, locale), canon)
            info["courses"] = []
            info["course_count"] = 0
            info["_courses_deferred"] = True
            info["_menus_deferred"] = True
        else:
            info = {**self.detail(venue["url"], locale, with_menu=False), "_menus_deferred": True}
        if on_photos:
            on_photos(info.get("hero_photo_urls") or [])
        return info

    def gallery(self, venue: dict, locale: str, *, categories=(1, 3, 4)) -> dict:
        sid = venue.get("id") or hotpepper_id(venue.get("url"))
        canon = canonical_url(sid or venue.get("url") or "")
        if sid:
            xml_url = f"{WEB_BASE}/s/flash/store_photo_slide/{sid[-2:]}/{sid}.xml"
            raw, read = optional(lambda: self._web_fetch(xml_url, locale), "")
            if read and raw:
                photos = parse_photo_slide(raw)
                if photos:
                    return {"url": canon, "photos": photos}
        info = self.detail(venue["url"], locale, with_menu=False)
        return {"url": info["url"], "photos": info.get("hero_photo_urls") or []}


def create_catalog(**kwargs) -> VenueCatalog:
    return HotPepperCatalog(**kwargs)


def search(args, *, catalog: HotPepperCatalog | None = None) -> dict:
    """CLI-compatible search entrypoint using live Hot Pepper web."""
    cat = catalog or HotPepperCatalog()
    query = SearchQuery.from_args(args)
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
    return cat.detail(url, locale)


def _marks_until(cat, sid: str, day: str, people: int, wanted: str | None) -> dict[str, str]:
    """Calendar marks up to the day, or to the last day on sale.

    The page shows two months from the asked one, but answers a month near the end with the current one.
    Then the later days are only on the calendar of the month before."""
    marks, rdt = cat.calendar_marks({"id": sid}, day, people, target_time=wanted), day.replace("-", "")
    for _ in range(3):
        end = max(marks, default=rdt)
        if rdt <= end:
            break
        marks = {**marks, **cat.calendar_marks({"id": sid}, end, people, target_time=wanted)}
        if max(marks) == end:
            break
    return marks


def booking_check(args, *, catalog: HotPepperCatalog | None = None) -> dict:
    """Pre-check the day, and the time of the chosen course or of a seat-only booking (never submits)."""
    return _BookingCheck(args, catalog).execute()


class _BookingCheck:
    """State for one booking_check call. Only values used across stages survive a stage."""

    def __init__(self, args, catalog):
        self.args = args
        self.catalog = catalog

    def execute(self):
        self.identify()
        self.calendar()
        self.form()
        self.stock_check()
        self.feedback_text()
        return self.result()

    def identify(self):
        self.cat = self.catalog or HotPepperCatalog()
        url = getattr(self.args, "url", None)
        self.sid = getattr(self.args, "id", None) or hotpepper_id(url)
        if not self.sid:
            raise ValueError("booking-check needs --url or --id for Hot Pepper")
        self.locale = getattr(self.args, "locale", "tw")
        self.people = getattr(self.args, "people", 2) or 2
        self.wanted = getattr(self.args, "time", None)
        self.plan_id = getattr(self.args, "plan_id", None)
        self.rdt = self.args.date.replace("-", "")[:8]

    def read_marks(self):
        try:
            return _marks_until(self.cat, self.sid, self.args.date, self.people, self.wanted)
        except OnlineBookingClosed:
            return None

    def calendar(self):
        self.marks, self.calendar_read = optional(self.read_marks, {})
        self.closed = self.marks is None
        self.marks = self.marks or {}
        self.mark = self.marks.get(self.rdt)
        self.mark_code, self.mark_meaning = describe_calendar_mark(self.mark)
        self.date_available = True if self.mark in ("◎", "○", "△") else (False if self.mark in ("×", "休") else None)
        self.course_list, self.courses_read = optional(lambda: self.cat.courses({"id": self.sid}, self.locale), [])

    def form(self):
        rtm = self.wanted.replace(":", "")[:4] if self.wanted and re.fullmatch(r"\d{2}:\d{2}", self.wanted) else None
        self.form_url = f"{WEB_BASE}/str{self.sid}/yoyaku/?RDT={self.rdt}&RPN={self.people}"
        if rtm:
            self.form_url += f"&RTM={rtm}"
        if self.plan_id:
            self.form_url += f"&{urllib.parse.urlencode({'CN': self.plan_id})}"
        self.slots: list[dict] = []
        self.slot_available: bool | None = False if self.date_available is False else None
        self.availability_status = {
            True: "date_only",
            False: "unavailable",
            None: "unknown" if self.calendar_read else "failed",
        }[self.date_available]
        if self.closed:
            self.availability_status = "unsupported"
        elif self.mark == "TEL":  # not full: the shop answers by phone
            self.availability_status = "phone_only"
        # Its calendar has open days and ends earlier: these seats are not on sale yet, which is not full.
        self.open_until = max(self.marks) if set(self.marks.values()) & set("◎○△□") and self.rdt > max(self.marks) else None
        if self.open_until:
            self.availability_status = "not_open_yet"
            self.open_until = f"{self.open_until[:4]}-{self.open_until[4:6]}-{self.open_until[6:8]}"

    def stock_check(self):
        self.stock = None
        # Without a chosen course, the seat-only one tells whether a table is free at that time.
        seat_only = next((c["plan_id"] for c in self.course_list if c.get("plan_id") and c.get("seat_only")), None)
        probe = self.plan_id or seat_only
        if self.wanted and probe and not self.closed and not self.open_until and self.mark != "TEL" and self.date_available is not False:
            self.stock, _ = optional(
                lambda: self.cat.course_time_stock({"id": self.sid}, self.args.date, self.wanted, self.people, probe),
                None,
            )
            if isinstance(self.stock, dict):
                if self.stock.get("instant_available"):
                    self.slot_available = True
                    self.availability_status = "available"
                    if self.stock.get("reserve_url"):
                        self.form_url = self.stock["reserve_url"]
                    self.slots = [{"time": self.wanted, "seats": self.stock.get("seats") or [], "form_url": self.form_url}]
                elif self.stock.get("request_available"):
                    self.slot_available = None
                    self.availability_status = "request_only"
                elif self.plan_id:
                    self.slot_available = False
                    self.availability_status = "unavailable"
                # Seats without a course can be full while a course is still sold: the day's mark stands.
            if not self.slots:
                valid_times, _ = optional(lambda: self.cat.selectable_times({"id": self.sid}, self.args.date, probe), [])
                if isinstance(valid_times, (list, tuple)):
                    for cand in _nearby_times(self.wanted, valid_times):
                        cand_stock, _ = optional(
                            lambda c=cand: self.cat.course_time_stock({"id": self.sid}, self.args.date, c, self.people, probe),
                            None,
                        )
                        if isinstance(cand_stock, dict) and cand_stock.get("instant_available"):
                            cand_rtm = cand.replace(":", "")[:4]
                            cand_url = cand_stock.get("reserve_url") or (
                                f"{WEB_BASE}/str{self.sid}/yoyaku/?RDT={self.rdt}&RPN={self.people}&RTM={cand_rtm}"
                                + (f"&{urllib.parse.urlencode({'CN': self.plan_id})}" if self.plan_id else "")
                            )
                            self.slots.append({"time": cand, "seats": cand_stock.get("seats") or [], "form_url": cand_url})

    def feedback_text(self):
        self.feedback = large_party_feedback(self.people, self.slots)
        self.nearby = [
            {"date": f"{d[:4]}-{d[4:6]}-{d[6:8]}", "mark": m, "available": True}
            for d, m in sorted(self.marks.items())
            if d > self.rdt and m in ("◎", "○", "△")
        ][:7] if self.date_available is False or self.mark == "TEL" else []
        nearby_slot_text = (
            f"附近可即時預約時段：{', '.join(s['time'] for s in self.slots)}。"
            if self.slots and self.slot_available is not True
            else ""
        )
        if self.availability_status == "available":
            self.note = f"指定時段 {self.wanted} 有可即時預約座位{'' if self.plan_id else '（僅訂座位，不含套餐）'}。Pre-check only: nothing was booked."
        elif self.availability_status == "request_only":
            self.note = f"指定時段 {self.wanted} 僅支援預約申請（需店家確認）。{nearby_slot_text}Pre-check only: nothing was booked."
        elif self.availability_status == "unavailable" and self.stock is not None:
            self.note = f"指定時段 {self.wanted} 此方案目前無可預約座位。{nearby_slot_text}Pre-check only: nothing was booked."
        elif self.closed:
            self.note = "這家店目前不受理網路訂位，請打電話詢問。Pre-check only: nothing was booked."
        elif self.open_until:
            self.note = f"目前只開放訂到 {self.open_until}，這天還沒開放，不是客滿。Pre-check only: nothing was booked."
        elif self.mark == "TEL":
            self.note = "這個日期或時段只能打電話向店家詢問。Pre-check only: nothing was booked."
        elif self.date_available:
            self.note = f"當天{self.mark_meaning}（標記 {self.mark}），具體時段未確認，請於官方頁面確認。{nearby_slot_text}Pre-check only: nothing was booked."
        else:
            self.note = f"當天{self.mark_meaning}，請於官方頁面確認。Pre-check only: nothing was booked."

    def result(self):
        return {
            "provider": "hotpepper",
            "id": self.sid,
            "date": self.args.date,
            "time": self.wanted,
            "people": self.people,
            "plan_id": self.plan_id,
            **({"reason": "online_booking_closed"} if self.closed else {}),
            **({"open_until": self.open_until} if self.open_until else {}),
            "telephone_url": f"{WEB_BASE}/str{self.sid}/tel/",  # shows the number that some shop pages leave out
            "calendar_mark": self.mark,
            "calendar_mark_code": self.mark_code,
            "calendar_mark_meaning": self.mark_meaning,
            "date_available": self.date_available,
            **({"day_states": states} if (states := iso_days(self.marks, _DAY_STATES)) else {}),
            "slots": self.slots,
            "slot_available": self.slot_available,
            "availability_status": self.availability_status,
            **({"large_party": self.feedback} if self.feedback else {}),
            **({"nearby_dates": self.nearby} if self.nearby else {}),
            **(
                {
                    "read_failed": [
                        key for key, ok in (("seats", self.calendar_read), ("courses", self.courses_read)) if not ok
                    ]
                }
                if not (self.calendar_read and self.courses_read)
                else {}
            ),
            "form_url": self.form_url if self.calendar_read else f"{WEB_BASE}/str{self.sid}/",
            "form": {
                "plans": self.course_list,
                "reserve_limits": [c["reserve_limit"] for c in self.course_list if c.get("reserve_limit")],
                "login_required": True,
                "guest_booking_supported": False,
                "manage_booking": {
                    "change_supported": True,
                    "cancel_supported": True,
                    "url": f"{WEB_BASE}/CSP/yoyaku/",
                    "guide_url": f"{WEB_BASE}/yoyaku/guide/",
                    "login_required": True,
                    "note": "Log in with Recruit ID on Hot Pepper to view, change, or cancel.",
                },
            },
            "note": self.note,
        }

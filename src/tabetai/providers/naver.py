"""Read public Naver Place restaurant facts over plain HTTP GraphQL.

Signed-out pages are enough: POST ``https://api.place.naver.com/graphql`` with
``Content-Type: application/json`` answers restaurant search, detail, visitor
reviews and photos. No login cookie is required. ``Accept-Language`` translates
shop names, categories, addresses and menus. Visitor review bodies stay in the
language they were written in.
"""

from __future__ import annotations

import gzip
import json
import re
import threading
import time
import urllib.request
from typing import Any, Callable
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit

from tabetai.providers.transport.errors import status_error

WEB_BASE = "https://m.place.naver.com"
GQL_URL = "https://api.place.naver.com/graphql"
_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_MAX_BODY = 8 * 1024 * 1024
_HOSTS = frozenset({
    "m.place.naver.com",
    "pcmap.place.naver.com",
    "place.naver.com",
    "nmap.place.naver.com",
})
_MAP_HOSTS = frozenset({"map.naver.com", "m.map.naver.com"})
_PHOTO_HOSTS = frozenset({
    "ldb-phinf.pstatic.net",
    "pup-review-phinf.pstatic.net",
    "naverbooking-phinf.pstatic.net",
    "blogfiles.pstatic.net",
})
_ID_RE = re.compile(r"^\d{6,}$")
_PATH_ID_RE = re.compile(r"/(?:restaurant|place|entry/place)/(\d{6,})(?:/|$)", re.I)
_TOKEN_RE = re.compile(r"\S+")
_COUNT_RE = re.compile(r"[^\d]")
_GAP_S = 0.1  # 24 signed-out GraphQL calls at this gap on 2026-12-28 all answered
_GATE = threading.Lock()
_LAST = 0.0

_ACCEPT_LANGUAGE = {
    "tw": "zh-TW,zh;q=0.9",
    "cn": "zh-CN,zh;q=0.9",
    "en": "en-US,en;q=0.9",
    "kr": "ko-KR,ko;q=0.9",
    "th": "th-TH,th;q=0.9",
    "ja": "ja-JP,ja;q=0.9",
    "jp": "ja-JP,ja;q=0.9",
}

# Naver Place search is strongest with Korean place and cuisine words.
_PLACE_ALIASES = {
    "seoul forest": "서울숲", "서울숲": "서울숲", "서울의숲": "서울숲",
    "seoul": "서울", "서울": "서울", "首爾": "서울", "首尔": "서울", "ソウル": "서울",
    "busan": "부산", "부산": "부산", "釜山": "부산", "プサン": "부산",
    "incheon": "인천", "인천": "인천", "仁川": "인천",
    "jeju": "제주", "제주": "제주", "濟州": "제주", "济州": "제주",
    "seongsu": "성수동", "성수": "성수동", "성수동": "성수동", "聖水": "성수동", "聖水洞": "성수동",
    "hongdae": "홍대", "홍대": "홍대", "弘大": "홍대",
    "myeongdong": "명동", "명동": "명동", "明洞": "명동",
    "gangnam": "강남", "강남": "강남", "江南": "강남",
    "itaewon": "이태원", "이태원": "이태원", "梨泰院": "이태원",
    "jongno": "종로", "종로": "종로", "鍾路": "종로", "钟路": "종로",
    "hongik": "홍대",
}

_CUISINE_ALIASES = {
    "sushi": "초밥", "초밥": "초밥", "스시": "초밥", "壽司": "초밥", "寿司": "초밥", "寿司屋": "초밥",
    "ramen": "라멘", "라멘": "라멘", "라면": "라면", "拉麵": "라멘", "拉面": "라멘", "ラーメン": "라멘",
    "korean bbq": "고기구이", "korean barbecue": "고기구이", "烤肉": "고기구이", "焼肉": "고기구이",
    "barbecue": "고기구이", "bbq": "고기구이", "구이": "고기구이", "고기구이": "고기구이",
    "cafe": "카페", "咖啡": "카페", "咖啡廳": "카페", "カフェ": "카페", "카페": "카페",
    "dessert": "디저트", "甜點": "디저트", "デザート": "디저트", "디저트": "디저트",
    "chicken": "치킨", "炸雞": "치킨", "치킨": "치킨",
    "noodle": "국수", "noodles": "국수", "麵": "국수", "국수": "국수",
    "korean": "한식", "韓式": "한식", "韩式": "한식", "한식": "한식", "韓国料理": "한식",
    "japanese": "일식", "日式": "일식", "일식": "일식",
    "chinese": "중식", "中式": "중식", "중식": "중식",
    "western": "양식", "西式": "양식", "양식": "양식",
    "restaurant": "맛집", "美食": "맛집", "맛집": "맛집", "餐廳": "맛집", "餐厅": "맛집",
}

_SORTS = {
    "reviews": "reviewCount",
    "review_count": "reviewCount",
    "popular": "reviewCount",
    "distance": "distance",
}

LIST_QUERY = """query getRestaurants($input: PlaceListInput) {
  restaurants: placeList(input: $input) {
    businesses {
      total
      items {
        id name category visitorReviewScore visitorReviewCount blogCafeReviewCount
        imageUrl imageUrls x y roadAddress address phone virtualPhone microReview
        visitorReviews { id review reviewId }
      }
    }
  }
}"""

DETAIL_QUERY = """query getDetail($id: String!, $deviceType: String) {
  business: placeDetail(input: { id: $id, isNx: false, deviceType: $deviceType }) {
    base { id name category roadAddress address phone virtualPhone coordinate { x y } }
    visitorReviewStats { review { avgRating totalCount } }
    images { totalImages images { origin } }
    placeMenus { items { name price { displayText } description images { url } } }
    description
    newBusinessHours { name businessStatusDescription { status description } }
  }
}"""

REVIEWS_QUERY = """query getVisitorReviews($input: VisitorReviewsInput) {
  visitorReviews(input: $input) {
    total
    items {
      id reviewId rating body language translatedText created visited nickname cursor
      author { nickname }
      media { type thumbnail }
    }
  }
}"""

PHOTOS_QUERY = """query getVisitorReviewPhotosInVisitorReviewTab($input: VisitorReviewPhotosInput) {
  visitorReviewPhotos(input: $input) { viewId originalUrl photoType }
}"""


def is_naver_host(host: str | None) -> bool:
    return bool(host) and host.lower() in _HOSTS


def restaurant_id(value: str | None) -> str | None:
    """Return the numeric Naver Place id from a URL, path, or bare id."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if _ID_RE.fullmatch(text):
        return text
    try:
        parts = urlsplit(text)
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    if parts.scheme in ("https", "http"):
        if parts.username or parts.password:
            return None
        if not (is_naver_host(host) or host in _MAP_HOSTS):
            return None
        match = _PATH_ID_RE.search(parts.path)
        return match.group(1) if match else None
    match = _PATH_ID_RE.search(text if text.startswith("/") else f"/{text}")
    return match.group(1) if match else None


def restaurant_url(restaurant: str | None) -> str | None:
    """Return the canonical HTTPS Naver Place restaurant URL."""
    ident = restaurant_id(restaurant) if restaurant and not _ID_RE.fullmatch(restaurant or "") else (
        restaurant if isinstance(restaurant, str) and _ID_RE.fullmatch(restaurant) else restaurant_id(restaurant)
    )
    if not ident:
        return None
    return f"{WEB_BASE}/restaurant/{ident}/home"


def accept_language(locale: str | None) -> str:
    return _ACCEPT_LANGUAGE.get((locale or "tw").strip().lower(), "zh-TW,zh;q=0.9")


def _aliases(table: dict[str, str]) -> dict[str, str]:
    return {key.casefold(): value for key, value in table.items()}


def _rewrite(text: str | None, table: dict[str, str]) -> str:
    """Replace whole place or cuisine words. A shorter alias never eats a longer name."""
    raw = (text or "").strip()
    if not raw:
        return raw
    mapped = _aliases(table)
    whole = mapped.get(raw.casefold())
    if whole:
        return whole
    rewritten = raw
    for phrase in sorted((key for key in table if " " in key), key=len, reverse=True):
        needle = phrase.casefold()
        low = rewritten.casefold()
        start = 0
        while True:
            index = low.find(needle, start)
            if index < 0:
                break
            before = low[index - 1] if index else " "
            after_at = index + len(needle)
            after = low[after_at] if after_at < len(low) else " "
            if not before.isalnum() and not after.isalnum():
                replacement = mapped[needle]
                rewritten = rewritten[:index] + replacement + rewritten[after_at:]
                low = rewritten.casefold()
                start = index + len(replacement)
            else:
                start = index + 1
    parts: list[str] = []
    last = 0
    for match in _TOKEN_RE.finditer(rewritten):
        token = match.group(0)
        parts.append(rewritten[last:match.start()])
        parts.append(mapped.get(token.casefold(), token))
        last = match.end()
    parts.append(rewritten[last:])
    return "".join(parts).strip()


def place_query(area: str | None) -> str:
    return _rewrite(area, _PLACE_ALIASES)


def cuisine_query(name: str | None) -> str:
    return _rewrite(name, _CUISINE_ALIASES)


def search_text(area: str | None, words: str | None = None) -> str:
    """Build the Korean Place query Naver answers most reliably."""
    place = place_query(area)
    cuisine = cuisine_query(words) if words else ""
    if place and cuisine:
        return f"{place} {cuisine}"
    if place:
        return f"{place} 맛집"
    return cuisine


def sort_key(sort: str | None) -> str | None:
    return _SORTS.get((sort or "").strip().lower())


def parse_count(value: Any) -> int | None:
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if not isinstance(value, str) or not value.strip():
        return None
    digits = _COUNT_RE.sub("", value)
    return int(digits) if digits else None


def parse_rating(value: Any) -> float | None:
    if isinstance(value, (int, float)) and value > 0:
        return float(value)
    if isinstance(value, str) and value.strip():
        try:
            rating = float(value.replace(",", ""))
        except ValueError:
            return None
        return rating if rating > 0 else None
    return None


def card_photo(url: str) -> str:
    """Naver's own smaller copy. An original is often too large for a card."""
    if not (urlsplit(url).hostname or "").endswith("-phinf.pstatic.net"):
        return url
    return "https://search.pstatic.net/common/?type=w560_sharpen&src=" + quote(url, safe="")


def photo_url(url: Any) -> str | None:
    if not isinstance(url, str):
        return None
    if url.startswith("http://"):
        url = "https://" + url[len("http://"):]
    if not url.startswith("https://"):
        return None
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    if parts.username or parts.password or host not in _PHOTO_HOSTS:
        return None
    return url


def _default_open(request: urllib.request.Request, timeout: float) -> bytes:
    """One GraphQL call at a time, with a short gap so a recommend does not burst."""
    global _LAST
    with _GATE:
        wait = _GAP_S - (time.monotonic() - _LAST)
        if wait > 0:
            time.sleep(wait)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read(_MAX_BODY + 1)
        finally:
            _LAST = time.monotonic()


def gql(
    operation: str,
    query: str,
    variables: dict[str, Any],
    *,
    locale: str = "tw",
    timeout: float = 20.0,
    opener: Callable | None = None,
) -> dict[str, Any]:
    """POST one Naver Place GraphQL operation and return its ``data`` object."""
    payload = [{"operationName": operation, "variables": variables, "query": query}]
    request = urllib.request.Request(
        GQL_URL,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Accept": "*/*",
            "Accept-Language": accept_language(locale),
            "Content-Type": "application/json",
            "Origin": WEB_BASE,
            "Referer": f"{WEB_BASE}/",
            "User-Agent": _USER_AGENT,
        },
        method="POST",
    )
    open_request = opener or _default_open
    try:
        raw = open_request(request, timeout)
    except HTTPError as error:
        retry_after = error.headers.get("Retry-After") if error.headers else None
        raise status_error(GQL_URL, error.code, f"Naver Place HTTP {error.code}", retry_after) from error
    if len(raw) > _MAX_BODY:
        raise ValueError(f"Naver Place response exceeded {_MAX_BODY} bytes")
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
        if len(raw) > _MAX_BODY:
            raise ValueError(f"Naver Place response exceeded {_MAX_BODY} bytes")
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("Naver Place GraphQL returned an unreadable payload") from error
    block = parsed[0] if isinstance(parsed, list) and parsed else parsed
    if not isinstance(block, dict):
        raise ValueError("Naver Place GraphQL returned an unexpected payload")
    if block.get("errors"):
        raise ValueError(f"Naver Place GraphQL rejected {operation}")
    data = block.get("data")
    if not isinstance(data, dict):
        raise ValueError(f"Naver Place GraphQL returned no data for {operation}")
    return data


def list_restaurants(
    query: str,
    *,
    start: int = 1,
    display: int = 20,
    locale: str = "tw",
    sort: str | None = None,
    opening: bool = False,
    opener: Callable | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "query": query,
        "start": max(1, int(start)),
        "display": max(1, int(display)),
        "deviceType": "mobile",
    }
    if sort:
        payload["sortingOrder"] = sort
    if opening:
        payload["filterOpening"] = "true"
    data = gql("getRestaurants", LIST_QUERY, {"input": payload}, locale=locale, opener=opener)
    businesses = ((data.get("restaurants") or {}).get("businesses") or {})
    items = businesses.get("items") if isinstance(businesses.get("items"), list) else []
    return {
        "total": businesses.get("total") if isinstance(businesses.get("total"), int) else len(items),
        "items": [row for row in items if isinstance(row, dict)],
    }


def restaurant(ident: str, *, locale: str = "tw", opener: Callable | None = None) -> dict[str, Any]:
    data = gql(
        "getDetail",
        DETAIL_QUERY,
        {"id": ident, "deviceType": "mobile"},
        locale=locale,
        opener=opener,
    )
    business = data.get("business")
    if not isinstance(business, dict):
        raise ValueError("Naver Place detail payload is missing")
    return business


def reviews(
    ident: str,
    *,
    size: int = 10,
    after: str | None = None,
    locale: str = "tw",
    opener: Callable | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "businessId": ident,
        "businessType": "restaurant",
        "item": "0",
        "size": max(1, int(size)),
        "includeContent": True,
    }
    if after:
        payload["after"] = after
    data = gql("getVisitorReviews", REVIEWS_QUERY, {"input": payload}, locale=locale, opener=opener)
    block = data.get("visitorReviews") if isinstance(data.get("visitorReviews"), dict) else {}
    items = block.get("items") if isinstance(block.get("items"), list) else []
    return {
        "total": block.get("total") if isinstance(block.get("total"), int) else len(items),
        "items": [row for row in items if isinstance(row, dict)],
    }


def photos(ident: str, *, locale: str = "tw", opener: Callable | None = None) -> list[dict[str, Any]]:
    data = gql(
        "getVisitorReviewPhotosInVisitorReviewTab",
        PHOTOS_QUERY,
        {"input": {"businessId": ident, "businessType": "restaurant", "type": "FLAT"}},
        locale=locale,
        opener=opener,
    )
    rows = data.get("visitorReviewPhotos")
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
